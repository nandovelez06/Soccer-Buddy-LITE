import streamlit as st
import pandas as pd
import numpy as np
import os
import io
import base64
import requests
import unicodedata
import matplotlib.pyplot as plt
from datetime import datetime, timedelta, timezone
from fpdf import FPDF

# -------------------------------------------------------------------------
# 1. CONFIGURACIÓN DE PÁGINA Y ESTILOS (MODO OSCURO INSTITUCIONAL)
# -------------------------------------------------------------------------
st.set_page_config(page_title="Soccer Buddy LITE Pro", layout="wide", page_icon="⚽")

st.markdown("""
    <style>
        .stApp { background-color: #0d0d0d; }
        [data-testid="stSidebar"] { background-color: #031711; }
        h1, h2, h3, h4, p, span, label, div { color: #f5f2eb; }
        div[data-testid="stMetric"] {
            background-color: #07261d;
            border: 1px solid #0d4234;
            border-radius: 10px;
            padding: 12px 15px;
        }
        div[data-testid="stMetricValue"] {
            color: #2ecc71 !important;
            font-weight: 700;
        }
        .stButton > button, .stDownloadButton > button {
            background-color: #0d4234 !important;
            color: #f5f2eb !important;
            border: 1px solid #1e7e62 !important;
            border-radius: 8px !important;
            font-weight: 600 !important;
            width: 100%;
        }
        .stButton > button:hover, .stDownloadButton > button:hover {
            background-color: #166650 !important;
            border-color: #2ecc71 !important;
        }
    </style>
""", unsafe_allow_html=True)

# -------------------------------------------------------------------------
# 2. CONSTANTES, ZONA HORARIA (COSTA RICA UTC-6) Y COLUMNAS
# -------------------------------------------------------------------------
TZ_CR = timezone(timedelta(hours=-6))
DB_FILE = "historial_lite_analytics.xlsx"
JUGADORES_INICIALES = ["Nando", "Douglas"]
FC_MAX_DEFAULT = 195
FC_REPOSO_DEFAULT = 58

CATEGORIAS = [
    "⚽ Entrenamiento de Futbol",
    "🏟️ Partido futbol 11",
    "👟 Partido futbol 5",
    "🏃 Salida a correr",
    "🏋️ Entrenamiento de fuerza",
    "⚡ Entrenamiento extra",
    "🧘 Descanso (Estiramiento y movilidad)"
]

MAPA_CATEGORIAS_LIMPIAS = {
    "⚽ Entrenamiento de Futbol": "Entrenamiento de Futbol",
    "🏟️ Partido futbol 11": "Partido futbol 11",
    "👟 Partido futbol 5": "Partido futbol 5",
    "🏃 Salida a correr": "Salida a correr",
    "🏋️ Entrenamiento de fuerza": "Entrenamiento de fuerza",
    "⚡ Entrenamiento extra": "Entrenamiento extra",
    "🧘 Descanso (Estiramiento y movilidad)": "Descanso (Estiramiento y movilidad)",
    "Entrenamiento de Futbol": "Entrenamiento de Futbol",
    "Partido futbol 11": "Partido futbol 11",
    "Partido futbol 5": "Partido futbol 5",
    "Salida a correr": "Salida a correr",
    "Entrenamiento de fuerza": "Entrenamiento de fuerza",
    "Entrenamiento extra": "Entrenamiento extra",
    "Descanso (Estiramiento y movilidad)": "Descanso (Estiramiento y movilidad)"
}

COLUMNAS_DB = [
    "Jugador", "FC Máx Perfil", "FC Reposo Perfil",
    "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo Medio (min/km)",
    "Sprints", "Cadencia (spm)", "FC Promedio (bpm)", "FC Máxima (bpm)",
    "Calorías Activas (kcal)", "Carga sRPE", "Carga TRIMP",
    "Carga Mecánica", "Eficiencia CV", "Densidad Sprints (sp/min)",
    "Distancia HSR Est (m)"
]

def ahora_cr():
    return datetime.now(TZ_CR).replace(tzinfo=None)

def limpiar_texto_pdf(texto):
    if pd.isna(texto) or texto is None:
        return ""
    s = str(texto).strip()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return s.strip()

def rescatar_categoria_fila(row):
    val = str(row.get("Tipo Sesión", "")).strip()
    if val in MAPA_CATEGORIAS_LIMPIAS:
        return MAPA_CATEGORIAS_LIMPIAS[val]
    val_sin_emoji = limpiar_texto_pdf(val)
    for k, v in MAPA_CATEGORIAS_LIMPIAS.items():
        if limpiar_texto_pdf(k).lower() == val_sin_emoji.lower() and val_sin_emoji != "":
            return v
    if val and val.lower() not in ["nan", "none", ""]:
        return val
    dist = float(row.get("Distancia (km)", 0) or 0)
    sprints = int(row.get("Sprints", 0) or 0)
    carga_srpe = float(row.get("Carga sRPE", 0) or 0)
    if dist == 0 and sprints == 0 and carga_srpe == 0:
        return "Descanso (Estiramiento y movilidad)"
    elif dist == 0 and sprints == 0:
        return "Entrenamiento de fuerza"
    elif dist > 0 and sprints == 0:
        return "Salida a correr"
    else:
        return "Entrenamiento de Futbol"

# -------------------------------------------------------------------------
# 3. MOTOR DE CÁLCULO UNIFICADO (ESTILO GPS STATSPORTS)
# -------------------------------------------------------------------------
def calcular_metricas_sesion(cat_limpia, duracion, esfuerzo, distancia, vel_max, ritmo, sprints, cadencia, fc_prom, fc_max_p, fc_rep_p):
    # El día de descanso (estiramiento y movilidad articular) no genera carga (0 en todas las cargas)
    if cat_limpia == "Descanso (Estiramiento y movilidad)":
        return {
            "Carga sRPE": 0.0,
            "Carga TRIMP": 0.0,
            "Carga Mecánica": 0.0,
            "Eficiencia CV": 0.0,
            "Densidad Sprints (sp/min)": 0.0,
            "Distancia HSR Est (m)": 0.0
        }

    carga_srpe = round(float(duracion) * float(esfuerzo), 1)
    rango_fc = max(float(fc_max_p) - float(fc_rep_p), 40.0)
    hrr = np.clip((float(fc_prom) - float(fc_rep_p)) / rango_fc, 0.0, 1.2)
    carga_trimp = round(float(duracion) * hrr * (0.64 * np.exp(1.92 * hrr)), 1)

    if cat_limpia in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        factor_cat = 1.20 if cat_limpia == "Partido futbol 11" else (1.15 if cat_limpia == "Partido futbol 5" else 1.0)
        factor_vel = max(vel_max / 22.0, 0.8) if vel_max > 0 else 1.0
        carga_mecanica = round(((distancia * 42.0) + (sprints * 14.0 * factor_vel)) * factor_cat, 1)
        proporcion_hsr = np.clip(0.08 + (densidad_sprints * 0.25), 0.05, 0.30)
        distancia_hsr = round((distancia * 1000) * proporcion_hsr, 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0

    elif cat_limpia == "Salida a correr":
        densidad_sprints = 0.0
        vel_efectiva = round(60.0 / ritmo, 1) if ritmo > 0 else 0.0
        factor_ritmo = np.clip(12.0 / vel_efectiva, 0.7, 1.5) if vel_efectiva > 0 else 1.0
        carga_mecanica = round((distancia * 35.0) / factor_ritmo, 1)
        distancia_hsr = round((distancia * 1000) * 0.25, 1) if (0 < ritmo <= 4.30) else 0.0
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0

    elif cat_limpia == "Entrenamiento extra":
        densidad_sprints = round(sprints / duracion, 2) if (duracion > 0 and sprints > 0) else 0.0
        if distancia > 0:
            factor_vel = max(vel_max / 22.0, 0.8) if vel_max > 0 else 1.0
            carga_mecanica = round((distancia * 38.0) + (sprints * 12.0 * factor_vel), 1)
            proporcion_hsr = np.clip(0.08 + (densidad_sprints * 0.25), 0.05, 0.30) if sprints > 0 else 0.0
            distancia_hsr = round((distancia * 1000) * proporcion_hsr, 1)
            eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        else:
            carga_mecanica = round(carga_srpe * 0.50, 1)
            distancia_hsr = 0.0
            eficiencia_cv = 0.0

    else:  # Entrenamiento de fuerza
        densidad_sprints = 0.0
        distancia_hsr = 0.0
        eficiencia_cv = 0.0
        carga_mecanica = round(carga_srpe * 0.45, 1)

    return {
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr
    }

def recalcular_historial_jugador(df_completo, jugador, nueva_fc_max, nueva_fc_rep):
    df_upd = df_completo.copy()
    mask = df_upd["Jugador"] == jugador
    for idx in df_upd[mask].index:
        row = df_upd.loc[idx]
        cat_limpia = rescatar_categoria_fila(row)
        nuevas_m = calcular_metricas_sesion(
            cat_limpia=cat_limpia,
            duracion=float(row.get("Duración (min)", 0) or 0),
            esfuerzo=float(row.get("Esfuerzo (1-10)", 5) or 5),
            distancia=float(row.get("Distancia (km)", 0) or 0),
            vel_max=float(row.get("Velocidad Máx (km/h)", 0) or 0),
            ritmo=float(row.get("Ritmo Medio (min/km)", 0) or 0),
            sprints=int(row.get("Sprints", 0) or 0),
            cadencia=int(row.get("Cadencia (spm)", 0) or 0),
            fc_prom=float(row.get("FC Promedio (bpm)", 120) or 120),
            fc_max_p=nueva_fc_max,
            fc_rep_p=nueva_fc_rep
        )
        df_upd.at[idx, "FC Máx Perfil"] = int(nueva_fc_max)
        df_upd.at[idx, "FC Reposo Perfil"] = int(nueva_fc_rep)
        df_upd.at[idx, "Tipo Sesión"] = cat_limpia
        for k, v in nuevas_m.items():
            df_upd.at[idx, k] = v
    return df_upd

def normalizar_dataframe(df):
    for col in COLUMNAS_DB:
        if col not in df.columns:
            df[col] = 0 if col not in ["Jugador", "Fecha", "Tipo Sesión"] else ""
    df = df[COLUMNAS_DB].copy()
    if not df.empty:
        df["Tipo Sesión"] = df.apply(rescatar_categoria_fila, axis=1)
        df["Fecha"] = pd.to_datetime(df["Fecha"], errors="coerce").dt.strftime("%Y-%m-%d")
    return df

# -------------------------------------------------------------------------
# 4. CONEXIÓN Y PERSISTENCIA CON GITHUB
# -------------------------------------------------------------------------
def github_config_valida():
    return "github" in st.secrets and "token" in st.secrets["github"] and "repo" in st.secrets["github"]

def cargar_datos_github():
    if not github_config_valida():
        if os.path.exists(DB_FILE):
            return normalizar_dataframe(pd.read_excel(DB_FILE, engine="openpyxl")), "local"
        return pd.DataFrame(columns=COLUMNAS_DB), "vacio"

    token = st.secrets["github"]["token"]
    repo = st.secrets["github"]["repo"]
    branch = st.secrets["github"].get("branch", "main")
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}?ref={branch}"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}

    try:
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            contenido = base64.b64decode(r.json()["content"])
            df = pd.read_excel(io.BytesIO(contenido), engine="openpyxl")
            return normalizar_dataframe(df), r.json()["sha"]
        elif r.status_code == 404:
            return pd.DataFrame(columns=COLUMNAS_DB), None
    except Exception as e:
        st.warning(f"No se pudo conectar con GitHub ({e}). Usando respaldo local.")

    if os.path.exists(DB_FILE):
        return normalizar_dataframe(pd.read_excel(DB_FILE, engine="openpyxl")), "local"
    return pd.DataFrame(columns=COLUMNAS_DB), "vacio"

def guardar_datos_github(df, mensaje_commit="Actualización historial Soccer Buddy LITE"):
    df = normalizar_dataframe(df)
    df.to_excel(DB_FILE, index=False, engine="openpyxl")

    if not github_config_valida():
        return True

    token = st.secrets["github"]["token"]
    repo = st.secrets["github"]["repo"]
    branch = st.secrets["github"].get("branch", "main")
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}

    sha = None
    try:
        r_get = requests.get(f"{url}?ref={branch}", headers=headers, timeout=10)
        if r_get.status_code == 200:
            sha = r_get.json()["sha"]
    except Exception:
        pass

    buffer = io.BytesIO()
    df.to_excel(buffer, index=False, engine="openpyxl")
    b64_content = base64.b64encode(buffer.getvalue()).decode("utf-8")

    payload = {
        "message": mensaje_commit,
        "content": b64_content,
        "branch": branch
    }
    if sha:
        payload["sha"] = sha

    try:
        r_put = requests.put(url, headers=headers, json=payload, timeout=15)
        return r_put.status_code in [200, 201]
    except Exception as e:
        st.error(f"Error sincronizando con GitHub: {e}")
        return False

# -------------------------------------------------------------------------
# 5. ANÁLISIS DE CARGA AGUDA:CRÓNICA (ACWR) Y REPORTES
# -------------------------------------------------------------------------
def calcular_acwr_jugador(df_jug, fecha_ref=None):
    if df_jug.empty:
        return 0.0, 0.0, 0.0, "Sin datos suficientes"

    if fecha_ref is None:
        fecha_ref = pd.to_datetime(ahora_cr().strftime("%Y-%m-%d"))
    else:
        fecha_ref = pd.to_datetime(fecha_ref)

    df_temp = df_jug.copy()
    df_temp["Fecha_dt"] = pd.to_datetime(df_temp["Fecha"], errors="coerce")
    df_temp = df_temp.dropna(subset=["Fecha_dt"])

    # Rellenar calendario diario continuo de los últimos 28 días para que los días de descanso (0)
    # y días sin sesión reduzcan el promedio móvil de carga aguda correctamente
    inicio_28 = fecha_ref - timedelta(days=27)
    rango_dias = pd.date_range(start=inicio_28, end=fecha_ref, freq="D")
    carga_diaria = df_temp.groupby("Fecha_dt")["Carga sRPE"].sum().reindex(rango_dias, fill_value=0.0)

    carga_aguda_7d = carga_diaria.iloc[-7:].mean()
    carga_cronica_28d = carga_diaria.mean()

    if carga_cronica_28d > 0:
        acwr = round(carga_aguda_7d / carga_cronica_28d, 2)
    else:
        acwr = 0.0

    if acwr == 0:
        estado = "Sin carga reciente"
    elif acwr < 0.80:
        estado = "Subentrenamiento / Descarga"
    elif 0.80 <= acwr <= 1.30:
        estado = "Zona Óptima (Sweet Spot)"
    elif 1.30 < acwr <= 1.50:
        estado = "Precaución (Carga Alta)"
    else:
        estado = "Riesgo Alto de Lesión"

    return round(carga_aguda_7d, 1), round(carga_cronica_28d, 1), acwr, estado

def generar_graficos_reporte(df_jug, jugador):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    fig.patch.set_facecolor("#0d0d0d")

    df_plot = df_jug.copy().sort_values("Fecha")
    df_plot["Fecha_corta"] = df_plot["Fecha"].str.slice(5, 10)

    # Gráfico 1: Evolución de Carga sRPE y TRIMP por sesión
    ax1 = axes[0]
    ax1.set_facecolor("#07261d")
    x = np.arange(len(df_plot))
    ax1.bar(x - 0.18, df_plot["Carga sRPE"], width=0.36, color="#2ecc71", label="Carga sRPE")
    ax1.bar(x + 0.18, df_plot["Carga TRIMP"], width=0.36, color="#3498db", label="Carga TRIMP")
    ax1.set_title(f"Cargas por Sesión - {jugador}", color="#f5f2eb", fontsize=10, fontweight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels(df_plot["Fecha_corta"], rotation=45, color="#f5f2eb", fontsize=8)
    ax1.tick_params(axis="y", colors="#f5f2eb")
    ax1.legend(facecolor="#031711", edgecolor="#1e7e62", labelcolor="#f5f2eb", fontsize=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.25, color="#f5f2eb")

    # Gráfico 2: Distribución de sesiones por Tipo de Sesión
    ax2 = axes[1]
    ax2.set_facecolor("#07261d")
    conteo_tipos = df_plot["Tipo Sesión"].value_counts()
    colores = ["#2ecc71", "#1abc9c", "#3498db", "#f1c40f", "#e67e22", "#9b59b6", "#95a5a6"]
    wedges, texts, autotexts = ax2.pie(
        conteo_tipos.values,
        labels=[limpiar_texto_pdf(t) for t in conteo_tipos.index],
        autopct="%1.0f%%",
        colors=colores[:len(conteo_tipos)],
        textprops={"color": "#f5f2eb", "fontsize": 8}
    )
    ax2.set_title("Distribución por Tipo de Sesión", color="#f5f2eb", fontsize=10, fontweight="bold")

    plt.tight_layout()
    img_buf = io.BytesIO()
    plt.savefig(img_buf, format="png", dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)
    img_buf.seek(0)
    return img_buf

def exportar_pdf_jugador(df_jug, jugador, fc_max, fc_rep):
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=12)

    # Encabezado
    pdf.set_fill_color(3, 23, 17)
    pdf.rect(0, 0, 297, 24, "F")
    pdf.set_text_color(46, 204, 113)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, limpiar_texto_pdf(f"SOCCER BUDDY LITE PRO - REPORTE DE RENDIMIENTO ({jugador.upper()})"), ln=True)
    pdf.set_text_color(245, 242, 235)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 6, limpiar_texto_pdf(f"Generado: {ahora_cr().strftime('%Y-%m-%d %H:%M')} (CR) | FC Max: {fc_max} bpm | FC Reposo: {fc_rep} bpm"), ln=True)
    pdf.ln(6)

    # Resumen ACWR
    aguda, cronica, acwr, estado = calcular_acwr_jugador(df_jug)
    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, limpiar_texto_pdf(f"Control de Carga (ACWR): {acwr} ({estado}) | Carga Aguda 7d: {aguda} | Carga Cronica 28d: {cronica}"), ln=True)
    pdf.ln(2)

    # Gráficos
    if not df_jug.empty:
        img_buf = generar_graficos_reporte(df_jug.tail(15), jugador)
        temp_img = "temp_chart_pdf.png"
        with open(temp_img, "wb") as f:
            f.write(img_buf.read())
        pdf.image(temp_img, x=10, w=275)
        if os.path.exists(temp_img):
            os.remove(temp_img)
        pdf.ln(4)

    # Tabla de registros
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(13, 66, 52)
    pdf.set_text_color(255, 255, 255)

    cols_pdf = [
        ("Fecha", 22),
        ("Tipo Sesión", 56),
        ("Duración (min)", 20),
        ("Esfuerzo (1-10)", 18),
        ("Distancia (km)", 22),
        ("Sprints", 16),
        ("FC Promedio (bpm)", 22),
        ("Carga sRPE", 22),
        ("Carga TRIMP", 22),
        ("Carga Mecánica", 24),
        ("Distancia HSR Est (m)", 26)
    ]

    for titulo, ancho in cols_pdf:
        pdf.cell(ancho, 7, limpiar_texto_pdf(titulo), border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("Helvetica", "", 7.5)
    pdf.set_text_color(20, 20, 20)
    df_sorted = df_jug.sort_values("Fecha", ascending=False)
    for _, row in df_sorted.iterrows():
        for col_name, ancho in cols_pdf:
            val = row.get(col_name, "")
            txt = limpiar_texto_pdf(val)
            pdf.cell(ancho, 6, txt[:34], border=1, align="C")
        pdf.ln()

    return bytes(pdf.output())

# -------------------------------------------------------------------------
# 6. INICIALIZACIÓN DE ESTADO Y BARRA LATERAL (PERFILES SIN CONTRASEÑA)
# -------------------------------------------------------------------------
if "df_db" not in st.session_state:
    df_cargado, _ = cargar_datos_github()
    st.session_state.df_db = df_cargado

df_db = st.session_state.df_db

with st.sidebar:
    st.title("⚽ Soccer Buddy LITE")
    st.caption("Control de Carga GPS & Fisiología")

    jugadores_en_db = sorted([j for j in df_db["Jugador"].dropna().unique().tolist() if str(j).strip() != ""])
    lista_jugadores = sorted(list(set(JUGADORES_INICIALES + jugadores_en_db)))

    jugador_activo = st.selectbox("👤 Perfil de Jugador", lista_jugadores)

    with st.expander("➕ Crear nuevo perfil (sin contraseña)", expanded=False):
        nuevo_nombre = st.text_input("Nombre del jugador", placeholder="Ej. Carlos")
        if st.button("Crear Perfil"):
            nombre_limpio = nuevo_nombre.strip()
            if nombre_limpio and nombre_limpio not in lista_jugadores:
                fila_init = {col: 0 for col in COLUMNAS_DB}
                fila_init["Jugador"] = nombre_limpio
                fila_init["FC Máx Perfil"] = FC_MAX_DEFAULT
                fila_init["FC Reposo Perfil"] = FC_REPOSO_DEFAULT
                fila_init["Fecha"] = ahora_cr().strftime("%Y-%m-%d")
                fila_init["Tipo Sesión"] = "Descanso (Estiramiento y movilidad)"
                st.session_state.df_db = pd.concat([st.session_state.df_db, pd.DataFrame([fila_init])], ignore_index=True)
                guardar_datos_github(st.session_state.df_db, f"Nuevo perfil: {nombre_limpio}")
                st.success(f"Perfil '{nombre_limpio}' creado.")
                st.rerun()
            else:
                st.warning("Ingresa un nombre válido que no exista aún.")

    # Obtener FC Máx y Reposo del perfil activo
    df_perfil_actual = st.session_state.df_db[st.session_state.df_db["Jugador"] == jugador_activo]
    if not df_perfil_actual.empty:
        fc_max_val = int(df_perfil_actual["FC Máx Perfil"].iloc[-1] or FC_MAX_DEFAULT)
        fc_rep_val = int(df_perfil_actual["FC Reposo Perfil"].iloc[-1] or FC_REPOSO_DEFAULT)
    else:
        fc_max_val = FC_MAX_DEFAULT
        fc_rep_val = FC_REPOSO_DEFAULT

    with st.expander("❤️ Configuración Fisiológica", expanded=True):
        fc_max_input = st.number_input("FC Máxima (bpm)", min_value=140, max_value=230, value=fc_max_val)
        fc_rep_input = st.number_input("FC Reposo (bpm)", min_value=35, max_value=100, value=fc_rep_val)
        if st.button("🔄 Recalcular Métricas del Perfil"):
            st.session_state.df_db = recalcular_historial_jugador(
                st.session_state.df_db, jugador_activo, fc_max_input, fc_rep_input
            )
            guardar_datos_github(st.session_state.df_db, f"Recálculo perfil {jugador_activo}")
            st.success("Métricas históricas recalculadas y sincronizadas.")
            st.rerun()

# -------------------------------------------------------------------------
# 7. INTERFAZ PRINCIPAL: REGISTRO DE SESIONES Y PANEL ANALÍTICO
# -------------------------------------------------------------------------
st.title(f"📊 Panel de Rendimiento — {jugador_activo}")

tab_registro, tab_analisis, tab_historial = st.tabs([
    "➕ Registrar Sesión / Descanso",
    "📈 Análisis y Cargas (ACWR)",
    "📋 Historial y Exportar PDF"
])

# --- TAB 1: REGISTRO DE SESIÓN ---
with tab_registro:
    st.subheader("Nueva Entrada en el Historial")

    col_f1, col_f2 = st.columns(2)
    with col_f1:
        fecha_sesion = st.date_input("📅 Fecha de la sesión", value=ahora_cr().date())
    with col_f2:
        categoria_sel = st.selectbox("🏷️ Tipo de Sesión", CATEGORIAS)

    cat_limpia = MAPA_CATEGORIAS_LIMPIAS[categoria_sel]

    if cat_limpia == "Descanso (Estiramiento y movilidad)":
        st.info("🧘 **Día de Descanso Activo:** Incluye únicamente estiramiento y movilidad articular. Se registrará con **0 de carga** (sRPE, TRIMP y Mecánica en 0) para reflejar la recuperación real en tu ratio ACWR.")
        duracion_mov = st.number_input("⏱️ Duración de estiramiento / movilidad (min)", min_value=0, max_value=120, value=20, step=5)
        if st.button("💾 Guardar Día de Descanso (Carga 0)"):
            nueva_fila = {
                "Jugador": jugador_activo,
                "FC Máx Perfil": int(fc_max_input),
                "FC Reposo Perfil": int(fc_rep_input),
                "Fecha": fecha_sesion.strftime("%Y-%m-%d"),
                "Tipo Sesión": cat_limpia,
                "Duración (min)": int(duracion_mov),
                "Esfuerzo (1-10)": 0,
                "Distancia (km)": 0.0,
                "Velocidad Máx (km/h)": 0.0,
                "Ritmo Medio (min/km)": 0.0,
                "Sprints": 0,
                "Cadencia (spm)": 0,
                "FC Promedio (bpm)": int(fc_rep_input),
                "FC Máxima (bpm)": int(fc_rep_input),
                "Calorías Activas (kcal)": 0,
                "Carga sRPE": 0.0,
                "Carga TRIMP": 0.0,
                "Carga Mecánica": 0.0,
                "Eficiencia CV": 0.0,
                "Densidad Sprints (sp/min)": 0.0,
                "Distancia HSR Est (m)": 0.0
            }
            st.session_state.df_db = pd.concat([st.session_state.df_db, pd.DataFrame([nueva_fila])], ignore_index=True)
            guardar_datos_github(st.session_state.df_db, f"Descanso registrado - {jugador_activo}")
            st.success("✅ Día de descanso (estiramiento y movilidad) guardado con Carga 0.")
            st.rerun()

    else:
        c1, c2, c3 = st.columns(3)
        with c1:
            duracion = st.number_input("⏱️ Duración (min)", min_value=5, max_value=240, value=60, step=5)
            esfuerzo = st.slider("🔥 Esfuerzo Percibido RPE (1-10)", min_value=1, max_value=10, value=7)
            calorias = st.number_input("⚡ Calorías Activas (kcal)", min_value=0, max_value=3000, value=500, step=10)

        with c2:
            fc_prom = st.number_input("💓 FC Promedio (bpm)", min_value=60, max_value=220, value=148)
            fc_max_ses = st.number_input("❤️‍🔥 FC Máxima Sesión (bpm)", min_value=70, max_value=230, value=182)
            cadencia = st.number_input("👟 Cadencia (spm)", min_value=0, max_value=240, value=155 if cat_limpia != "Entrenamiento de fuerza" else 0)

        with c3:
            if cat_limpia == "Entrenamiento de fuerza":
                distancia = 0.0
                vel_max = 0.0
                ritmo = 0.0
                sprints = 0
                st.caption("Para fuerza se calcula carga interna (sRPE/TRIMP) y carga mecánica muscular.")
            elif cat_limpia == "Salida a correr":
                distancia = st.number_input("📏 Distancia (km)", min_value=0.0, max_value=50.0, value=5.0, step=0.1)
                ritmo = st.number_input("⏱️ Ritmo Medio (min/km)", min_value=0.0, max_value=15.0, value=5.0, step=0.05)
                vel_max = round(60.0 / ritmo, 1) if ritmo > 0 else 0.0
                sprints = 0
            else:
                # Futbol, Partido 11, Partido 5 o Entrenamiento extra
                distancia = st.number_input("📏 Distancia (km)", min_value=0.0, max_value=30.0, value=6.5 if cat_limpia != "Entrenamiento extra" else 2.0, step=0.1)
                vel_max = st.number_input("🚀 Velocidad Máx (km/h)", min_value=0.0, max_value=40.0, value=26.5 if cat_limpia != "Entrenamiento extra" else 20.0, step=0.5)
                sprints = st.number_input("⚡ Sprints", min_value=0, max_value=150, value=18 if cat_limpia != "Entrenamiento extra" else 5, step=1)
                ritmo = round(duracion / distancia, 2) if distancia > 0 else 0.0

        if st.button("💾 Guardar Sesión en Historial"):
            metricas = calcular_metricas_sesion(
                cat_limpia=cat_limpia,
                duracion=duracion,
                esfuerzo=esfuerzo,
                distancia=distancia,
                vel_max=vel_max,
                ritmo=ritmo,
                sprints=sprints,
                cadencia=cadencia,
                fc_prom=fc_prom,
                fc_max_p=fc_max_input,
                fc_rep_p=fc_rep_input
            )
            nueva_fila = {
                "Jugador": jugador_activo,
                "FC Máx Perfil": int(fc_max_input),
                "FC Reposo Perfil": int(fc_rep_input),
                "Fecha": fecha_sesion.strftime("%Y-%m-%d"),
                "Tipo Sesión": cat_limpia,
                "Duración (min)": int(duracion),
                "Esfuerzo (1-10)": int(esfuerzo),
                "Distancia (km)": round(float(distancia), 2),
                "Velocidad Máx (km/h)": round(float(vel_max), 1),
                "Ritmo Medio (min/km)": round(float(ritmo), 2),
                "Sprints": int(sprints),
                "Cadencia (spm)": int(cadencia),
                "FC Promedio (bpm)": int(fc_prom),
                "FC Máxima (bpm)": int(fc_max_ses),
                "Calorías Activas (kcal)": int(calorias),
                **metricas
            }
            st.session_state.df_db = pd.concat([st.session_state.df_db, pd.DataFrame([nueva_fila])], ignore_index=True)
            guardar_datos_github(st.session_state.df_db, f"Nueva sesión {cat_limpia} - {jugador_activo}")
            st.success(f"✅ Sesión '{cat_limpia}' guardada y sincronizada.")
            st.rerun()

# --- TAB 2: ANÁLISIS Y CARGAS ---
with tab_analisis:
    df_jug = st.session_state.df_db[st.session_state.df_db["Jugador"] == jugador_activo].copy()

    if df_jug.empty:
        st.info("Aún no hay sesiones registradas para este jugador.")
    else:
        aguda, cronica, acwr, estado = calcular_acwr_jugador(df_jug)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Ratio Aguda:Crónica (ACWR)", f"{acwr}", delta=estado)
        m2.metric("Carga Aguda (7 días)", f"{aguda}")
        m3.metric("Carga Crónica (28 días)", f"{cronica}")
        sesiones_activas = len(df_jug[df_jug["Tipo Sesión"] != "Descanso (Estiramiento y movilidad)"])
        dias_descanso = len(df_jug[df_jug["Tipo Sesión"] == "Descanso (Estiramiento y movilidad)"])
        m4.metric("Sesiones / Descansos", f"{sesiones_activas} / {dias_descanso}")

        st.markdown("---")
        img_buf = generar_graficos_reporte(df_jug.tail(15), jugador_activo)
        st.image(img_buf, use_container_width=True)

# --- TAB 3: HISTORIAL Y EXPORTACIÓN ---
with tab_historial:
    df_jug = st.session_state.df_db[st.session_state.df_db["Jugador"] == jugador_activo].copy()

    if df_jug.empty:
        st.info("No hay registros disponibles para exportar.")
    else:
        df_mostrar = df_jug.sort_values("Fecha", ascending=False).reset_index(drop=True)
        st.dataframe(df_mostrar, use_container_width=True)

        col_d1, col_d2 = st.columns(2)
        with col_d1:
            pdf_bytes = exportar_pdf_jugador(df_jug, jugador_activo, fc_max_input, fc_rep_input)
            st.download_button(
                label="📄 Descargar Reporte PDF con Gráficos",
                data=pdf_bytes,
                file_name=f"Soccer_Buddy_{jugador_activo}_{ahora_cr().strftime('%Y%m%d')}.pdf",
                mime="application/pdf"
            )
        with col_d2:
            excel_buf = io.BytesIO()
            st.session_state.df_db.to_excel(excel_buf, index=False, engine="openpyxl")
            st.download_button(
                label="📊 Descargar Excel Completo (.xlsx)",
                data=excel_buf.getvalue(),
                file_name=DB_FILE,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

        with st.expander("🗑️ Eliminar un registro del historial"):
            opciones_borrar = [
                f"{idx} | {row['Fecha']} — {row['Tipo Sesión']} (sRPE: {row['Carga sRPE']})"
                for idx, row in df_jug.sort_values("Fecha", ascending=False).iterrows()
            ]
            sel_borrar = st.selectbox("Selecciona el registro a eliminar", opciones_borrar)
            if st.button("Eliminar Registro Seleccionado"):
                idx_a_borrar = int(sel_borrar.split(" | ")[0])
                st.session_state.df_db = st.session_state.df_db.drop(index=idx_a_borrar).reset_index(drop=True)
                guardar_datos_github(st.session_state.df_db, f"Registro eliminado - {jugador_activo}")
                st.success("Registro eliminado correctamente.")
                st.rerun()
