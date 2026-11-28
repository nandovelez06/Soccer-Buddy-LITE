import streamlit as st
import pandas as pd
import numpy as np
import os
import io
import base64
import requests
import matplotlib.pyplot as plt
from fpdf import FPDF
from datetime import datetime, timedelta, timezone

# 1. Configuración de página y estilos personalizados (Modo Oscuro Puro)
st.set_page_config(page_title="Soccer Buddy LITE Pro", layout="wide", page_icon="⚽")

st.markdown("""
    <style>
        .stApp { background-color: #0d0d0d; }
        [data-testid="stSidebar"] { background-color: #031711; }
        h1, h2, h3, h4, p, span, label { color: #f5f2eb !important; }
        .stSlider, .stNumberInput, .stSelectbox, .stDateInput { color: #f5f2eb; }
        div[data-testid="stMetricBlock"] {
            background-color: #07261d;
            border: 1px solid #0d4234;
            border-radius: 8px;
            padding: 10px;
        }
    </style>
""", unsafe_allow_html=True)

# --- CONFIGURACIÓN FISIOLÓGICA Y DE REPOSITORIO ---
DB_FILE = "historial_lite_analytics.xlsx"
FC_MAX_HISTORICA = 195
FC_REPOSO = 58
TZ_CR = timezone(timedelta(hours=-6))  # Hora local Costa Rica (UTC-6)

CATEGORIAS = [
    "Entrenamiento de Futbol",
    "Salida a correr",
    "Entrenamiento de fuerza",
    "Partido futbol 11",
    "Partido futbol 5"
]

COLUMNAS_BASE = [
    "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo (min/km)", "Sprints",
    "FC Promedio (bpm)", "FC Máxima (bpm)", "Calorías Activas (kcal)",
    "Carga sRPE", "Carga TRIMP", "Carga Mecánica",
    "Eficiencia CV", "Densidad Sprints (sp/min)", "Distancia HSR Est (m)"
]

def ahora_cr():
    return datetime.now(TZ_CR).replace(tzinfo=None)

def limpiar_texto_pdf(texto):
    if pd.isna(texto):
        return "-"
    s = str(texto).strip()
    reemplazos = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u",
        "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U",
        "ñ": "n", "Ñ": "N", "ü": "u", "Ü": "U",
        "—": "-", "–": "-", "•": "-"
    }
    for k, v in reemplazos.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "ignore").decode("latin-1").strip()

def extraer_categoria_fila(row):
    """Recupera la categoría sin importar el nombre exacto de la columna en Excel."""
    posibles_cols = ["Tipo Sesión", "Tipo Sesion", "Categoria", "Categoría", "Tipo_Sesion", "Disciplina"]
    for col in posibles_cols:
        if col in row.index and pd.notna(row[col]) and str(row[col]).strip() != "":
            val = limpiar_texto_pdf(row[col])
            if val and val != "-":
                return val
    # Si la fila antigua tenía el campo vacío, inferirlo por sus métricas
    dist = float(row.get("Distancia (km)", 0) or 0)
    spr = int(row.get("Sprints", 0) or 0)
    if dist == 0 and spr == 0:
        return "Entrenamiento de fuerza"
    elif spr == 0 and dist > 0:
        return "Salida a correr"
    return "Entrenamiento de Futbol"

# --- FUNCIONES DE SINCRONIZACIÓN CON GITHUB ---
def github_configurado():
    return "github" in st.secrets and "token" in st.secrets["github"] and "repo" in st.secrets["github"]

def cargar_desde_github():
    if not github_configurado():
        return None, None, "Sin configuración de GitHub en Secrets."
    token = st.secrets["github"]["token"]
    repo = st.secrets["github"]["repo"]
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
    resp = requests.get(url, headers=headers, timeout=15)
    if resp.status_code == 200:
        data = resp.json()
        contenido = base64.b64decode(data["content"])
        df = pd.read_excel(io.BytesIO(contenido), engine="openpyxl")
        return df, data["sha"], "OK"
    elif resp.status_code == 404:
        return pd.DataFrame(columns=COLUMNAS_BASE), None, "NUEVO"
    else:
        return None, None, f"Error GitHub ({resp.status_code}): {resp.text}"

def guardar_en_github(df, mensaje_commit="Actualización Soccer Buddy LITE"):
    df.to_excel(DB_FILE, index=False, engine="openpyxl")
    if not github_configurado():
        return True, "Guardado localmente."
    token = st.secrets["github"]["token"]
    repo = st.secrets["github"]["repo"]
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
    sha_actual = None
    check = requests.get(url, headers=headers, timeout=15)
    if check.status_code == 200:
        sha_actual = check.json().get("sha")
    buffer = io.BytesIO()
    df.to_excel(buffer, index=False, engine="openpyxl")
    contenido_b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
    payload = {"message": mensaje_commit, "content": contenido_b64}
    if sha_actual:
        payload["sha"] = sha_actual
    resp = requests.put(url, headers=headers, json=payload, timeout=20)
    if resp.status_code in [200, 201]:
        return True, "Sincronizado en GitHub."
    return False, f"Error al subir a GitHub ({resp.status_code}): {resp.text}"

# --- CARGA Y NORMALIZACIÓN DE DATOS ---
estado_nube = ""
if github_configurado():
    df_gh, _, msg_gh = cargar_desde_github()
    if df_gh is not None:
        df_historial = df_gh
        estado_nube = "☁️ Sincronizado con GitHub" if msg_gh == "OK" else "☁️ Listo para crear Excel en GitHub"
    else:
        st.sidebar.error(msg_gh)
        df_historial = pd.read_excel(DB_FILE) if os.path.exists(DB_FILE) else pd.DataFrame(columns=COLUMNAS_BASE)
        estado_nube = "⚠️ Modo respaldo local"
else:
    df_historial = pd.read_excel(DB_FILE) if os.path.exists(DB_FILE) else pd.DataFrame(columns=COLUMNAS_BASE)
    estado_nube = "💾 Modo local (Configura Secrets de GitHub)"

# Normalizar columnas antiguas o vacías para que SIEMPRE exista "Tipo Sesión" con datos
if not df_historial.empty:
    # Unificar posibles nombres alternativos de columna
    for alt in ["Tipo Sesion", "Categoria", "Categoría", "Tipo_Sesion", "Disciplina"]:
        if alt in df_historial.columns:
            if "Tipo Sesión" not in df_historial.columns:
                df_historial["Tipo Sesión"] = df_historial[alt]
            else:
                df_historial["Tipo Sesión"] = df_historial["Tipo Sesión"].fillna(df_historial[alt])
    df_historial["Tipo Sesión"] = df_historial.apply(extractar_categoria_fila, axis=1)

for col in COLUMNAS_BASE:
    if col not in df_historial.columns:
        df_historial[col] = 0.0 if col not in ["Fecha", "Tipo Sesión"] else ""

if not df_historial.empty:
    df_historial["Fecha"] = pd.to_datetime(df_historial["Fecha"])

# --- MOTOR DE CÁLCULO MULTIDEPORTE ---
def calcular_metricas(categoria, duracion, esfuerzo, fc_prom, fc_max, calorias, distancia=0.0, vel_max=0.0, sprints=0, ritmo=0.0):
    carga_srpe = round(duracion * esfuerzo, 1)
    hrr = max(0.0, min(1.2, (fc_prom - FC_REPOSO) / (FC_MAX_HISTORICA - FC_REPOSO)))
    carga_trimp = round(duracion * hrr * (0.64 * np.exp(1.92 * hrr)), 1)

    if categoria in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        factor_hsr = 0.14 if categoria == "Partido futbol 11" else (0.12 if categoria == "Partido futbol 5" else 0.09)
        distancia_hsr_est = round((distancia * 1000) * factor_hsr, 1)
        factor_mec = 1.20 if categoria == "Partido futbol 5" else (1.10 if categoria == "Partido futbol 11" else 0.95)
        carga_mecanica = round(((distancia * 55) + (sprints * 14) + (duracion * 0.8)) * factor_mec, 1)
        ritmo_calc = round(duracion / distancia, 2) if distancia > 0 else 0.0

    elif categoria == "Salida a correr":
        sprints = 0
        densidad_sprints = 0.0
        vel_max = round(60 / ritmo, 1) if ritmo > 0 else 0.0
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        if ritmo > 0 and ritmo <= 4.30:
            distancia_hsr_est = round((distancia * 1000) * 0.35, 1)
            factor_ritmo = 1.25
        elif ritmo > 0 and ritmo <= 5.15:
            distancia_hsr_est = round((distancia * 1000) * 0.15, 1)
            factor_ritmo = 1.00
        else:
            distancia_hsr_est = 0.0
            factor_ritmo = 0.75
        carga_mecanica = round((distancia * 45 * factor_ritmo) + (duracion * 0.6), 1)
        ritmo_calc = round(ritmo, 2)

    else:  # Entrenamiento de fuerza
        distancia = 0.0
        vel_max = 0.0
        ritmo_calc = 0.0
        sprints = 0
        densidad_sprints = 0.0
        distancia_hsr_est = 0.0
        eficiencia_cv = round(calorias / fc_prom, 2) if fc_prom > 0 else 0.0
        carga_mecanica = round(carga_srpe * 0.55, 1)

    return {
        "Distancia (km)": round(distancia, 2),
        "Velocidad Máx (km/h)": round(vel_max, 1),
        "Ritmo (min/km)": ritmo_calc,
        "Sprints": int(sprints),
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr_est
    }

# --- GENERACIÓN DE REPORTE PDF ---
def generar_reporte_pdf(df_datos, diag):
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    # Encabezado institucional
    pdf.set_fill_color(3, 23, 17)
    pdf.rect(0, 0, 210, 28, "F")
    if os.path.exists("logo_lite.png"):
        try:
            pdf.image("logo_lite.png", x=10, y=4, w=20)
            x_titulo = 35
        except Exception:
            x_titulo = 12
    else:
        x_titulo = 12

    pdf.set_xy(x_titulo, 7)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_text_color(245, 242, 235)
    pdf.cell(0, 7, "SOCCER BUDDY LITE PRO - REPORTE DE RENDIMIENTO", ln=True)
    pdf.set_x(x_titulo)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(180, 220, 200)
    pdf.cell(0, 5, f"Analisis Multideporte y Prevencion de Lesiones | Generado: {ahora_cr().strftime('%d/%m/%Y %H:%M')}", ln=True)

    # Sección 1: Diagnóstico ACWR y Fatiga
    pdf.set_y(33)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(13, 66, 52)
    pdf.cell(0, 7, f"1. DIAGNOSTICO DE FATIGA Y RIESGO DE LESION ({diag['etiqueta_ventana']})", ln=True)

    pdf.set_fill_color(242, 246, 244)
    pdf.set_draw_color(13, 66, 52)
    pdf.rect(10, 41, 190, 26, "DF")

    pdf.set_xy(14, 43)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(92, 6, f"ACWR Cardiovascular: {diag['acwr_cv']} - {limpiar_texto_pdf(diag['estado_cv'])}")
    pdf.cell(92, 6, f"ACWR Mecanico/GPS: {diag['acwr_mec']} - {limpiar_texto_pdf(diag['estado_mec'])}", ln=True)

    pdf.set_x(14)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(62, 6, f"Monotonia Semanal: {diag['monotonia']}")
    pdf.cell(62, 6, f"Tension (Strain): {int(diag['strain'])} UA")
    pdf.cell(62, 6, f"Carga Aguda (7d): {diag['aguda_cv']:.1f} UA", ln=True)

    pdf.set_x(14)
    pdf.set_font("Helvetica", "I", 8.5)
    pdf.set_text_color(60, 60, 60)
    pdf.multi_cell(182, 4.5, f"Recomendacion: {limpiar_texto_pdf(diag['detalle'])}")

    # Sección 2: Gráficos en alta resolución
    pdf.set_y(72)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(13, 66, 52)
    pdf.cell(0, 7, "2. ANALISIS GRAFICO DE CARGAS MULTIDEPORTE", ln=True)

    df_diario = df_datos.groupby(df_datos["Fecha"].dt.date).agg({
        "Carga TRIMP": "sum",
        "Carga Mecánica": "sum"
    }).reset_index()
    df_diario["Fecha_str"] = pd.to_datetime(df_diario["Fecha"]).dt.strftime("%d/%m")

    # Gráfico 1: Evolución Diaria
    fig1, ax1 = plt.subplots(figsize=(8.2, 2.7), dpi=160)
    ax1.bar(df_diario["Fecha_str"], df_diario["Carga TRIMP"], color="#1b9e77", alpha=0.85, label="Carga Cardiovascular (TRIMP)")
    ax1.plot(df_diario["Fecha_str"], df_diario["Carga Mecánica"], color="#d95f02", marker="o", linewidth=2, label="Carga Mecanica / GPS")
    ax1.set_title("Evolucion de Carga Diaria: Cardiovascular vs. Mecanica", fontsize=10, fontweight="bold")
    ax1.set_ylabel("Unidades de Carga (UA)", fontsize=8.5)
    ax1.tick_params(axis="x", rotation=35, labelsize=8)
    ax1.tick_params(axis="y", labelsize=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    ax1.legend(fontsize=8, loc="upper left")
    plt.tight_layout()
    buf1 = io.BytesIO()
    fig1.savefig(buf1, format="png")
    plt.close(fig1)
    buf1.seek(0)
    pdf.image(buf1, x=10, y=80, w=190)

    # Gráfico 2: Acumulado por Categoría (garantizando nombres limpios y visibles)
    df_cat = df_datos.copy()
    df_cat["Cat_Limpia"] = df_cat["Tipo Sesión"].apply(limpiar_texto_pdf)
    resumen_cat = df_cat.groupby("Cat_Limpia")[["Carga TRIMP", "Carga Mecánica"]].sum().reset_index()

    fig2, ax2 = plt.subplots(figsize=(8.2, 2.7), dpi=160)
    x_idx = np.arange(len(resumen_cat))
    ancho = 0.36
    ax2.bar(x_idx - ancho/2, resumen_cat["Carga TRIMP"], width=ancho, color="#0d4234", label="TRIMP Acumulado")
    ax2.bar(x_idx + ancho/2, resumen_cat["Carga Mecánica"], width=ancho, color="#27ae60", label="Carga Mecanica Acumulada")
    ax2.set_xticks(x_idx)
    ax2.set_xticklabels(resumen_cat["Cat_Limpia"], fontsize=8.5, fontweight="bold")
    ax2.set_title("Carga Acumulada por Disciplina / Categoria", fontsize=10, fontweight="bold")
    ax2.set_ylabel("Carga Total (UA)", fontsize=8.5)
    ax2.tick_params(axis="y", labelsize=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(fontsize=8, loc="upper left")
    plt.tight_layout()
    buf2 = io.BytesIO()
    fig2.savefig(buf2, format="png")
    plt.close(fig2)
    buf2.seek(0)
    pdf.image(buf2, x=10, y=148, w=190)

    # Sección 3: Tabla completa de registros en página 2
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(13, 66, 52)
    pdf.cell(0, 8, f"3. HISTORIAL COMPLETO DE SESIONES ({len(df_datos)} REGISTROS)", ln=True)

    # Anchos ajustados para que quepa perfecto el nombre de la categoría (total = 190 mm)
    anchos = [19, 43, 10, 10, 14, 20, 10, 13, 15, 18, 18]
    encabezados = ["Fecha", "Tipo de Sesion", "Min", "RPE", "Dist", "Vel/Ritmo", "Spr", "FC", "sRPE", "TRIMP", "C.Mec"]

    pdf.set_fill_color(13, 66, 52)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.5)
    for w, h in zip(anchos, encabezados):
        pdf.cell(w, 7, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("Helvetica", "", 7.2)
    pdf.set_text_color(20, 20, 20)
    df_ord = df_datos.sort_values(by="Fecha", ascending=False)

    for idx, (_, r) in enumerate(df_ord.iterrows()):
        if pdf.get_y() > 275:
            pdf.add_page()
            pdf.set_fill_color(13, 66, 52)
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("Helvetica", "B", 7.5)
            for w, h in zip(anchos, encabezados):
                pdf.cell(w, 7, h, border=1, align="C", fill=True)
            pdf.ln()
            pdf.set_font("Helvetica", "", 7.2)
            pdf.set_text_color(20, 20, 20)

        fill_row = (idx % 2 == 1)
        pdf.set_fill_color(245, 248, 246) if fill_row else pdf.set_fill_color(255, 255, 255)

        cat_txt = limpiar_texto_pdf(r["Tipo Sesión"])[:26]
        dist_txt = f"{r['Distancia (km)']:.1f}k" if r["Distancia (km)"] > 0 else "-"
        if "correr" in cat_txt.lower() and r["Ritmo (min/km)"] > 0:
            vel_txt = f"{r['Ritmo (min/km)']:.2f} m/k"
        elif r["Velocidad Máx (km/h)"] > 0:
            vel_txt = f"{r['Velocidad Máx (km/h)']:.1f} km/h"
        else:
            vel_txt = "-"
        spr_txt = str(int(r["Sprints"])) if r["Sprints"] > 0 else "-"

        valores = [
            r["Fecha"].strftime("%Y-%m-%d"),
            cat_txt,
            str(int(r["Duración (min)"])),
            str(int(r["Esfuerzo (1-10)"])),
            dist_txt,
            vel_txt,
            spr_txt,
            str(int(r["FC Promedio (bpm)"])),
            f"{int(r['Carga sRPE'])}",
            f"{r['Carga TRIMP']:.1f}",
            f"{r['Carga Mecánica']:.1f}"
        ]

        for i, (w, val) in enumerate(zip(anchos, valores)):
            alineacion = "L" if i == 1 else "C"
            pdf.cell(w, 6, val, border=1, align=alineacion, fill=fill_row)
        pdf.ln()

    salida = pdf.output()
    return bytes(salida) if isinstance(salida, (bytes, bytearray)) else salida.encode("latin-1")

# --- BARRA LATERAL IZQUIERDA ---
with st.sidebar:
    if os.path.exists("logo_lite.png"):
        st.image("logo_lite.png", use_container_width=True)
    st.caption(estado_nube)
    st.divider()
    st.markdown("### 📝 Registrar Nueva Sesión")

    tipo_sesion = st.selectbox("Categoría de Entrenamiento", CATEGORIAS)

    with st.form("form_registro", clear_on_submit=True):
        fecha = st.date_input("Fecha de la Sesión", ahora_cr().date())
        duracion = st.number_input("Duración Total (minutos)", min_value=1, max_value=300, value=60)
        esfuerzo = st.slider("Esfuerzo Percibido (RPE 1-10)", 1, 10, 7)

        distancia, vel_max, sprints, ritmo = 0.0, 0.0, 0, 0.0

        if tipo_sesion in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
            st.markdown("**Datos GPS (Pitch Pulse):**")
            distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=30.0, value=6.2, step=0.1)
            vel_max = st.number_input("Velocidad Máxima (km/h)", min_value=0.0, max_value=45.0, value=25.0, step=0.1)
            sprints = st.number_input("Sprints Realizados", min_value=0, max_value=120, value=14)
        elif tipo_sesion == "Salida a correr":
            st.markdown("**Datos Apple Watch (Entreno):**")
            distancia = st.number_input("Distancia Recorrida (km)", min_value=0.1, max_value=42.2, value=5.0, step=0.1)
            ritmo = st.number_input("Ritmo Medio (min/km)", min_value=2.30, max_value=12.00, value=5.00, step=0.05)
        else:
            st.info("💪 Carga neuromuscular calculada por duración, RPE y pulso.")

        st.markdown("**Datos Cardiovasculares (Apple Watch):**")
        fc_prom = st.number_input("FC Promedio (bpm)", min_value=40, max_value=220, value=152)
        fc_max = st.number_input("FC Máxima (bpm)", min_value=40, max_value=220, value=182)
        calorias = st.number_input("Calorías Activas (kcal)", min_value=0, max_value=2500, value=550)

        submit = st.form_submit_button("Guardar y Sincronizar")

        if submit:
            m = calcular_metricas(
                categoria=tipo_sesion, duracion=duracion, esfuerzo=esfuerzo,
                fc_prom=fc_prom, fc_max=fc_max, calorias=calorias,
                distancia=distancia, vel_max=vel_max, sprints=sprints, ritmo=ritmo
            )
            nueva_fila = {
                "Fecha": pd.to_datetime(fecha),
                "Tipo Sesión": str(tipo_sesion),
                "Duración (min)": int(duracion),
                "Esfuerzo (1-10)": int(esfuerzo),
                "Distancia (km)": m["Distancia (km)"],
                "Velocidad Máx (km/h)": m["Velocidad Máx (km/h)"],
                "Ritmo (min/km)": m["Ritmo (min/km)"],
                "Sprints": m["Sprints"],
                "FC Promedio (bpm)": int(fc_prom),
                "FC Máxima (bpm)": int(fc_max),
                "Calorías Activas (kcal)": int(calorias),
                "Carga sRPE": m["Carga sRPE"],
                "Carga TRIMP": m["Carga TRIMP"],
                "Carga Mecánica": m["Carga Mecánica"],
                "Eficiencia CV": m["Eficiencia CV"],
                "Densidad Sprints (sp/min)": m["Densidad Sprints (sp/min)"],
                "Distancia HSR Est (m)": m["Distancia HSR Est (m)"]
            }
            df_historial = pd.concat([df_historial, pd.DataFrame([nueva_fila])], ignore_index=True)
            ok, msg = guardar_en_github(df_historial, f"Nueva sesión: {tipo_sesion} ({fecha})")
            if ok:
                st.success(f"¡Sesión guardada! ({msg})")
                st.rerun()
            else:
                st.error(msg)

# --- CUERPO PRINCIPAL ---
st.title("⚽ Soccer Buddy - Versión LITE Pro")
st.subheader("Control Integrado de Carga (Fútbol + Carrera + Fuerza)")

if not df_historial.empty:
    df_historial = df_historial.sort_values(by="Fecha").reset_index(drop=True)
    ultima_fecha = df_historial["Fecha"].max()
    primera_fecha = df_historial["Fecha"].min()

    # Agrupación diaria para soportar dobles sesiones en un mismo día
    df_diario = df_historial.groupby(df_historial["Fecha"].dt.date).agg({
        "Carga TRIMP": "sum",
        "Carga Mecánica": "sum",
        "Carga sRPE": "sum"
    }).reset_index()
    df_diario["Fecha"] = pd.to_datetime(df_diario["Fecha"])

    # Cálculo inteligente de semanas reales activas (1 a 4 semanas)
    dias_historial = max(1, (ultima_fecha - primera_fecha).days + 1)
    semanas_reales = min(4.0, max(1.0, dias_historial / 7.0))
    etiqueta_ventana = f"ACWR 7:28 dias" if semanas_reales >= 3.5 else f"Calibracion: Semana {int(np.ceil(semanas_reales))} de 4"

    aguda_cv = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=6))]["Carga TRIMP"].sum()
    cronica_cv = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=27))]["Carga TRIMP"].sum() / semanas_reales
    acwr_cv = round(aguda_cv / cronica_cv, 2) if cronica_cv > 0 else 0.0

    aguda_mec = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=6))]["Carga Mecánica"].sum()
    cronica_mec = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=27))]["Carga Mecánica"].sum() / semanas_reales
    acwr_mec = round(aguda_mec / cronica_mec, 2) if cronica_mec > 0 else 0.0

    # Monotonía y Tensión (Strain) de los últimos 7 días
    rango_7d = pd.date_range(ultima_fecha - timedelta(days=6), ultima_fecha)
    serie_7d = df_diario.set_index("Fecha").reindex(rango_7d, fill_value=0)["Carga sRPE"]
    monotonia = round(serie_7d.mean() / serie_7d.std(), 2) if serie_7d.std() > 0 else 0.0
    strain = round(serie_7d.sum() * monotonia, 0)

    def clasificar_acwr(valor):
        if valor < 0.8:
            return "🟢 BAJO", "#2ecc71", "Carga por debajo de tu promedio habitual. Ideal en descarga, pero insuficiente para mejorar."
        elif valor <= 1.3:
            return "🟢 ÓPTIMO", "#27ae60", "Zona dulce de rendimiento: estímulo positivo con bajo riesgo de lesión."
        elif valor <= 1.5:
            return "🟡 PRECAUCIÓN", "#f39c12", "Pico moderado de fatiga semanal. Vigila sobrecargas en isquiotibiales y pantorrillas."
        else:
            return "🔴 ALTO RIESGO", "#e74c3c", "Incremento brusco de carga aguda frente a tu historial. Reduce volumen de carrera/pesas y enfócate en regeneración."

    est_cv, col_cv, det_cv = clasificar_acwr(acwr_cv)
    est_mec, col_mec, det_mec = clasificar_acwr(acwr_mec)

    diagnostico_pdf = {
        "acwr_cv": acwr_cv,
        "estado_cv": est_cv,
        "acwr_mec": acwr_mec,
        "estado_mec": est_mec,
        "monotonia": monotonia,
        "strain": strain,
        "aguda_cv": aguda_cv,
        "etiqueta_ventana": etiqueta_ventana,
        "detalle": det_mec if acwr_mec >= acwr_cv else det_cv
    }

    col_tit, col_btn_pdf = st.columns([3, 1])
    with col_tit:
        st.write(f"### 🛡️ Semáforo Multideporte de Prevención de Lesiones ({etiqueta_ventana})")
    with col_btn_pdf:
        pdf_bytes = generar_reporte_pdf(df_historial, diagnostico_pdf)
        st.download_button(
            label="📄 Descargar Reporte PDF",
            data=pdf_bytes,
            file_name=f"Soccer_Buddy_LITE_{ahora_cr().strftime('%Y%m%d')}.pdf",
            mime="application/pdf",
            use_container_width=True
        )

    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"""
        <div style="background-color:{col_cv}; padding:15px; border-radius:8px; text-align:center;">
            <p style="margin:0; font-size:14px;">ACWR Cardiovascular (TRIMP)</p>
            <h2 style="margin:4px 0;">{acwr_cv} — {est_cv}</h2>
        </div>
        """, unsafe_allow_html=True)
    with c2:
        st.markdown(f"""
        <div style="background-color:{col_mec}; padding:15px; border-radius:8px; text-align:center;">
            <p style="margin:0; font-size:14px;">ACWR Mecánico / GPS (Impacto)</p>
            <h2 style="margin:4px 0;">{acwr_mec} — {est_mec}</h2>
        </div>
        """, unsafe_allow_html=True)

    st.caption(f"ℹ️ **Diagnóstico:** {diagnostico_pdf['detalle']}")
    st.divider()

    ultima = df_historial.iloc[-1]
    st.write(f"### 📊 Última Sesión: {ultima['Tipo Sesión']} ({ultima['Fecha'].strftime('%d/%m/%Y')})")
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Carga TRIMP", f"{ultima['Carga TRIMP']}")
    m2.metric("Carga Mecánica", f"{ultima['Carga Mecánica']}")
    m3.metric("Carga sRPE", f"{int(ultima['Carga sRPE'])}")
    m4.metric("Monotonía 7d", f"{monotonia}")
    m5.metric("Tensión (Strain)", f"{int(strain)}")

    st.divider()

    g1, g2 = st.columns(2)
    with g1:
        st.write("#### 📈 Evolución Diaria de Carga (Cardio vs. Mecánica)")
        chart_diario = df_diario.set_index("Fecha")[["Carga TRIMP", "Carga Mecánica"]]
        st.line_chart(chart_diario)
    with g2:
        st.write("#### 🏋️‍♂️ Carga Acumulada por Categoría")
        chart_cat = df_historial.groupby("Tipo Sesión")[["Carga TRIMP", "Carga Mecánica"]].sum()
        st.bar_chart(chart_cat)

    st.divider()
    st.write("### 📋 Historial Completo de Entrenamientos y Partidos")

    # Preparar tabla de visualización en pantalla asegurando que "Tipo Sesión" esté visible al inicio
    df_mostrar = df_historial.sort_values(by="Fecha", ascending=False).copy()
    df_mostrar["Fecha"] = df_mostrar["Fecha"].dt.strftime("%Y-%m-%d")
    cols_vista = [
        "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
        "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo (min/km)", "Sprints",
        "FC Promedio (bpm)", "Carga sRPE", "Carga TRIMP", "Carga Mecánica"
    ]
    st.dataframe(df_mostrar[cols_vista], use_container_width=True, hide_index=True)

    with st.expander("🗑️ Eliminar un registro"):
        opciones_borrar = [
            f"{i} | {row['Fecha'].strftime('%Y-%m-%d')} - {row['Tipo Sesión']} ({row['Duración (min)']} min)"
            for i, row in df_historial.iterrows()
        ]
        seleccion = st.selectbox("Selecciona la sesión a eliminar:", opciones_borrar)
        if st.button("Eliminar Sesión Seleccionada"):
            idx_borrar = int(seleccion.split(" | ")[0])
            df_historial = df_historial.drop(index=idx_borrar).reset_index(drop=True)
            ok, msg = guardar_en_github(df_historial, "Eliminación de sesión en Soccer Buddy LITE")
            if ok:
                st.success(f"Registro eliminado. ({msg})")
                st.rerun()
            else:
                st.error(msg)
else:
    st.info("👋 Bienvenido a **Soccer Buddy LITE Pro**. Registra tu primera sesión de Fútbol, Carrera o Fuerza en la barra lateral.")
