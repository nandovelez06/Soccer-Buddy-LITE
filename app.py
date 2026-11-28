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

# 1. CONFIGURACIÓN DE PÁGINA Y ESTILOS (MODO OSCURO PURO)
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
            padding: 12px;
        }
        .stButton>button, .stDownloadButton>button {
            background-color: #0d4234 !important;
            color: #f5f2eb !important;
            border: 1px solid #197a60 !important;
            border-radius: 6px;
            font-weight: bold;
        }
        .stButton>button:hover, .stDownloadButton>button:hover {
            background-color: #14634e !important;
            border-color: #2ecc71 !important;
        }
    </style>
""", unsafe_allow_html=True)

# 2. CONSTANTES Y ZONA HORARIA LOCAL (COSTA RICA UTC-6)
TZ_CR = timezone(timedelta(hours=-6))
DB_FILE = "historial_lite_analytics.xlsx"
FC_MAX_HISTORICA = 195
FC_REPOSO = 58

COLUMNAS_BASE = [
    "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo Medio (min/km)", "Sprints",
    "FC Promedio (bpm)", "FC Máxima (bpm)", "Calorías Activas (kcal)",
    "Carga sRPE", "Carga TRIMP", "Carga Mecánica", "Eficiencia CV",
    "Densidad Sprints (sp/min)", "Distancia HSR Est (m)"
]

def ahora_cr():
    return datetime.now(TZ_CR)

def limpiar_texto_latin1(texto):
    """Sanitiza emojis y acentos para evitar celdas vacías en fpdf2 y gráficos."""
    if pd.isna(texto):
        return ""
    s = str(texto)
    reemplazos = {
        "⚽": "", "🏃": "", "🏋️": "", "🏟️": "", "🥅": "",
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u",
        "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U",
        "ñ": "n", "Ñ": "N", "–": "-", "—": "-"
    }
    for k, v in reemplazos.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "ignore").decode("latin-1").strip()

# 3. PERSISTENCIA EN GITHUB
def obtener_config_github():
    try:
        token = st.secrets["github"]["token"]
        repo = st.secrets["github"]["repo"]
        branch = st.secrets["github"].get("branch", "main")
        return token, repo, branch
    except Exception:
        return None, None, None

def cargar_datos():
    token, repo, branch = obtener_config_github()
    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}?ref={branch}"
        headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code == 200:
                contenido_b64 = resp.json()["content"]
                bytes_excel = base64.b64decode(contenido_b64)
                with open(DB_FILE, "wb") as f:
                    f.write(bytes_excel)
                df = pd.read_excel(io.BytesIO(bytes_excel), engine="openpyxl")
                st.session_state["gh_status"] = "☁️ Sincronizado con GitHub"
                return normalizar_columnas(df)
            elif resp.status_code == 404:
                st.session_state["gh_status"] = "☁️ Listo para crear Excel en GitHub"
            else:
                st.session_state["gh_status"] = f"⚠️ Aviso GitHub ({resp.status_code})"
        except Exception as e:
            st.session_state["gh_status"] = f"⚠️ Modo local temporal ({e})"

    if os.path.exists(DB_FILE):
        df = pd.read_excel(DB_FILE, engine="openpyxl")
        return normalizar_columnas(df)
    return pd.DataFrame(columns=COLUMNAS_BASE)

def normalizar_columnas(df):
    for col in COLUMNAS_BASE:
        if col not in df.columns:
            df[col] = 0.0 if col not in ["Fecha", "Tipo Sesión"] else ""
    if not df.empty:
        df["Fecha"] = pd.to_datetime(df["Fecha"])
    return df[COLUMNAS_BASE]

def guardar_datos(df):
    df.to_excel(DB_FILE, index=False, engine="openpyxl")
    token, repo, branch = obtener_config_github()
    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
        headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
        sha = None
        try:
            get_resp = requests.get(f"{url}?ref={branch}", headers=headers, timeout=10)
            if get_resp.status_code == 200:
                sha = get_resp.json().get("sha")
        except Exception:
            pass

        with open(DB_FILE, "rb") as f:
            contenido_b64 = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "message": f"Actualización historial Soccer Buddy LITE ({ahora_cr().strftime('%Y-%m-%d %H:%M')})",
            "content": contenido_b64,
            "branch": branch
        }
        if sha:
            payload["sha"] = sha

        try:
            put_resp = requests.put(url, headers=headers, json=payload, timeout=15)
            if put_resp.status_code in [200, 201]:
                st.session_state["gh_status"] = "☁️ Guardado en GitHub"
            else:
                st.warning(f"Guardado local, pero GitHub respondió: {put_resp.status_code}")
        except Exception as e:
            st.warning(f"Guardado local; error de red con GitHub: {e}")

# 4. MOTOR DE CÁLCULO MULTIDEPORTE (ESTILO GPS STATSPORTS)
def calcular_metricas_sesion(categoria, duracion, esfuerzo, fc_prom, fc_max, calorias,
                             distancia=0.0, vel_max=0.0, sprints=0, ritmo_medio=0.0):
    # 1. Carga Subjetiva (sRPE)
    carga_srpe = round(duracion * esfuerzo, 1)

    # 2. Carga Cardiovascular (TRIMP de Banister por Reserva Cardíaca)
    reserva = max(FC_MAX_HISTORICA - FC_REPOSO, 1)
    intensidad_fc = np.clip((fc_prom - FC_REPOSO) / reserva, 0.0, 1.2)
    carga_trimp = round(duracion * intensidad_fc * (0.64 * np.exp(1.92 * intensidad_fc)), 1)

    # 3. Carga Mecánica / Neuromuscular Calibrada por Disciplina
    cat_limpia = limpiar_texto_latin1(categoria)

    if cat_limpia in ["Entrenamiento Futbol", "Partido Futbol 11", "Partido Futbol 5"]:
        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        # Factor de densidad neuromuscular: Fútbol 5 exige más aceleraciones/frenadas por minuto
        factor_modalidad = 1.15 if "5" in cat_limpia else (1.05 if "11" in cat_limpia else 0.95)
        # Distancia de alta intensidad estimada (HSR > 19.8 km/h)
        factor_vel = max((vel_max - 18.0) / 10.0, 0.05) if vel_max > 0 else 0.08
        distancia_hsr = round((distancia * 1000) * min(factor_vel, 0.22) + (sprints * 12), 1)
        # Carga mecánica calibrada (~300-550 UA en partidos intensos)
        carga_mecanica = round(((distancia * 45) + (sprints * 14) + (carga_srpe * 0.25)) * factor_modalidad, 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        ritmo_guardado = round(duracion / distancia, 2) if distancia > 0 else 0.0

    elif cat_limpia == "Salida a Correr":
        densidad_sprints = 0.0
        vel_estimada = round(60.0 / ritmo_medio, 1) if ritmo_medio > 0 else 0.0
        vel_max = vel_estimada
        # Si el ritmo es rápido (< 4:30 min/km), suma metros a alta intensidad
        distancia_hsr = round((distancia * 1000) * 0.15, 1) if (0 < ritmo_medio <= 4.5) else 0.0
        # Trote regenerativo corto (~40-80 UA); tirada larga rápida (~200-350 UA)
        factor_ritmo = max(1.4 - (ritmo_medio * 0.12), 0.55) if ritmo_medio > 0 else 0.75
        carga_mecanica = round((distancia * 38 * factor_ritmo) + (carga_srpe * 0.15), 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        ritmo_guardado = round(ritmo_medio, 2)

    else:  # Entrenamiento Fuerza
        distancia = 0.0
        vel_max = 0.0
        sprints = 0
        densidad_sprints = 0.0
        distancia_hsr = 0.0
        eficiencia_cv = round(calorias / fc_prom, 2) if fc_prom > 0 else 0.0
        ritmo_guardado = 0.0
        # Desgaste neuromuscular proporcional al esfuerzo y duración (~100-240 UA)
        carga_mecanica = round((carga_srpe * 0.45) + (calorias * 0.12), 1)

    return {
        "Distancia (km)": round(distancia, 2),
        "Velocidad Máx (km/h)": round(vel_max, 1),
        "Ritmo Medio (min/km)": ritmo_guardado,
        "Sprints": int(sprints),
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr
    }

# 5. MOTOR DE PREVENCIÓN DE LESIONES (ACWR INTELIGENTE + MONOTONÍA + STRAIN)
def calcular_indicadores_fatiga(df):
    df_ord = df.sort_values("Fecha").reset_index(drop=True)
    ultima_fecha = df_ord["Fecha"].max()
    primera_fecha = df_ord["Fecha"].min()

    # Agrupar por fecha (soporta dobles sesiones el mismo día)
    diario = df_ord.groupby("Fecha", as_index=False).agg({
        "Carga TRIMP": "sum",
        "Carga Mecánica": "sum",
        "Carga sRPE": "sum"
    })

    # Ventana Aguda (últimos 7 días)
    inicio_aguda = ultima_fecha - timedelta(days=6)
    df_aguda = diario[diario["Fecha"] >= inicio_aguda]
    aguda_trimp = df_aguda["Carga TRIMP"].sum()
    aguda_mec = df_aguda["Carga Mecánica"].sum()

    # Ventana Crónica (últimos 28 días) con calibración de semanas activas reales
    inicio_cronica = ultima_fecha - timedelta(days=27)
    df_cronica = diario[diario["Fecha"] >= inicio_cronica]
    dias_historial = max((ultima_fecha - primera_fecha).days + 1, 1)
    semanas_reales = min(max(dias_historial / 7.0, 1.0), 4.0)

    cronica_trimp_sem = df_cronica["Carga TRIMP"].sum() / semanas_reales if df_cronica["Carga TRIMP"].sum() > 0 else 1.0
    cronica_mec_sem = df_cronica["Carga Mecánica"].sum() / semanas_reales if df_cronica["Carga Mecánica"].sum() > 0 else 1.0

    acwr_cv = round(aguda_trimp / cronica_trimp_sem, 2)
    acwr_mec = round(aguda_mec / cronica_mec_sem, 2)

    # Monotonía y Tensión (Strain) sobre los últimos 7 días calendario (rellenando días de descanso con 0)
    rango_7d = pd.date_range(start=inicio_aguda, end=ultima_fecha, freq="D")
    serie_7d = df_aguda.set_index("Fecha").reindex(rango_7d, fill_value=0)["Carga sRPE"]
    media_7d = serie_7d.mean()
    std_7d = serie_7d.std(ddof=0)
    monotonia = round(media_7d / std_7d, 2) if std_7d > 0 else 0.0
    strain = round(serie_7d.sum() * monotonia, 1)

    en_calibracion = dias_historial < 21
    return {
        "acwr_cv": acwr_cv,
        "acwr_mec": acwr_mec,
        "aguda_trimp": round(aguda_trimp, 1),
        "aguda_mec": round(aguda_mec, 1),
        "monotonia": monotonia,
        "strain": strain,
        "semanas_reales": round(semanas_reales, 1),
        "en_calibracion": en_calibracion,
        "diario": diario
    }

# 6. GENERADOR DE REPORTE PDF PROFESIONAL
def generar_reporte_pdf(df, stats):
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    # Encabezado oscuro institucional
    pdf.set_fill_color(3, 23, 17)
    pdf.rect(0, 0, 210, 28, "F")

    if os.path.exists("logo_lite.png"):
        try:
            pdf.image("logo_lite.png", x=10, y=4, w=20)
        except Exception:
            pass

    pdf.set_text_color(245, 242, 235)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_xy(34, 7)
    pdf.cell(0, 7, "SOCCER BUDDY LITE PRO - REPORTE DE RENDIMIENTO", ln=True)

    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(34, 15)
    fecha_gen = ahora_cr().strftime("%d/%m/%Y %H:%M")
    pdf.cell(0, 5, f"Analisis Multideporte y Prevencion de Lesiones | Generado: {fecha_gen} (CR)", ln=True)

    # Sección 1: Diagnóstico ACWR
    pdf.set_xy(10, 34)
    pdf.set_text_color(13, 13, 13)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "1. DIAGNOSTICO DE FATIGA Y RIESGO DE LESION (ACWR 7:28 DIAS)", ln=True)

    pdf.set_fill_color(240, 245, 243)
    pdf.set_draw_color(180, 200, 192)
    pdf.rect(10, 42, 190, 26, "FD")

    def etiqueta_acwr(val):
        if val < 0.8:
            return f"{val} - Bajo"
        elif val <= 1.3:
            return f"{val} - Optimo"
        elif val <= 1.5:
            return f"{val} - Moderado"
        return f"{val} - Alto"

    pdf.set_xy(14, 45)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(92, 6, f"ACWR Cardiovascular: {etiqueta_acwr(stats['acwr_cv'])}")
    pdf.cell(92, 6, f"ACWR Mecanico/GPS: {etiqueta_acwr(stats['acwr_mec'])}", ln=True)

    pdf.set_x(14)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(62, 6, f"Monotonia Semanal: {stats['monotonia']}")
    pdf.cell(62, 6, f"Tension (Strain): {int(stats['strain'])} UA")
    pdf.cell(62, 6, f"Carga Aguda (7d): {stats['aguda_trimp']} UA", ln=True)

    pdf.set_x(14)
    pdf.set_font("Helvetica", "I", 8.5)
    max_acwr = max(stats["acwr_cv"], stats["acwr_mec"])
    if stats["en_calibracion"]:
        rec = f"Fase de calibracion ({stats['semanas_reales']} sem. registradas). Continua registrando tus sesiones para estabilizar tu linea base de 28 dias."
    elif max_acwr > 1.5:
        rec = "Alerta roja: Incremento brusco de carga aguda frente a tu historial de 28 dias. Prioriza descarga activa y recuperacion muscular."
    elif max_acwr >= 0.8:
        rec = "Zona optima: Estimulo multideporte equilibrado entre futbol, carrera y fuerza con bajo riesgo estructural."
    else:
        rec = "Carga baja respecto a tu base cronica. Puedes incrementar progresivamente volumen o intensidad."
    pdf.multi_cell(182, 4.5, limpiar_texto_latin1(f"Recomendacion: {rec}"))

    # Sección 2: Gráficos de alta resolución
    pdf.set_xy(10, 72)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "2. ANALISIS GRAFICO DE CARGAS MULTIDEPORTE", ln=True)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8.2, 5.4), dpi=160)
    plt.subplots_adjust(hspace=0.48)

    # Gráfico 1: Evolución diaria
    diario = stats["diario"].tail(14)
    fechas_str = diario["Fecha"].dt.strftime("%d/%m")
    ax1.bar(fechas_str, diario["Carga TRIMP"], color="#2e9e7b", width=0.55, label="Carga Cardiovascular (TRIMP)")
    ax1.plot(fechas_str, diario["Carga Mecánica"], color="#c85a17", marker="o", linewidth=2, label="Carga Mecanica / GPS")
    ax1.set_title("Evolucion de Carga Diaria: Cardiovascular vs. Mecanica", fontsize=10, fontweight="bold")
    ax1.set_ylabel("Unidades (UA)", fontsize=8)
    ax1.tick_params(axis="x", rotation=30, labelsize=8)
    ax1.tick_params(axis="y", labelsize=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    ax1.legend(loc="upper left", fontsize=7.5)

    # Gráfico 2: Acumulado por categoría (con nombres limpios y visibles)
    df_cat = df.copy()
    df_cat["CatLimpia"] = df_cat["Tipo Sesión"].apply(limpiar_texto_latin1)
    resumen_cat = df_cat.groupby("CatLimpia", as_index=False).agg({
        "Carga TRIMP": "sum",
        "Carga Mecánica": "sum"
    })
    x = np.arange(len(resumen_cat))
    ancho = 0.36
    ax2.bar(x - ancho/2, resumen_cat["Carga TRIMP"], width=ancho, color="#123d30", label="TRIMP Acumulado")
    ax2.bar(x + ancho/2, resumen_cat["Carga Mecánica"], width=ancho, color="#27ae60", label="Carga Mecanica Acumulada")
    ax2.set_title("Carga Acumulada por Disciplina / Categoria", fontsize=10, fontweight="bold")
    ax2.set_ylabel("Carga Total (UA)", fontsize=8)
    ax2.set_xticks(x)
    ax2.set_xticklabels(resumen_cat["CatLimpia"], fontsize=8)
    ax2.tick_params(axis="y", labelsize=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(loc="upper left", fontsize=7.5)

    img_buf = io.BytesIO()
    fig.savefig(img_buf, format="png", bbox_inches="tight")
    plt.close(fig)
    img_buf.seek(0)

    pdf.image(img_buf, x=12, y=80, w=186)

    # Sección 3: Tabla completa en Página 2
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, f"3. HISTORIAL COMPLETO DE SESIONES ({len(df)} REGISTROS)", ln=True)

    headers = ["Fecha", "Categoria", "Min", "RPE", "Dist(km)", "Vel/Ritmo", "Spr", "FC Pro", "sRPE", "TRIMP", "C.Mec"]
    widths = [21, 39, 11, 10, 16, 23, 10, 14, 14, 16, 16]

    pdf.set_fill_color(15, 23, 20)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.5)
    for h, w in zip(headers, widths):
        pdf.cell(w, 7, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.5)
    df_tabla = df.sort_values("Fecha", ascending=False)

    for idx, row in df_tabla.iterrows():
        cat_txt = limpiar_texto_latin1(row["Tipo Sesión"])[:22]
        fecha_txt = row["Fecha"].strftime("%Y-%m-%d")
        dist_txt = f"{row['Distancia (km)']:.1f}" if row["Distancia (km)"] > 0 else "-"
        if "Correr" in cat_txt and row["Ritmo Medio (min/km)"] > 0:
            vel_txt = f"{row['Ritmo Medio (min/km)']:.2f} m/k"
        elif row["Velocidad Máx (km/h)"] > 0:
            vel_txt = f"{row['Velocidad Máx (km/h)']:.1f} km/h"
        else:
            vel_txt = "-"
        spr_txt = str(int(row["Sprints"])) if row["Sprints"] > 0 else "-"

        vals = [
            fecha_txt,
            cat_txt,
            str(int(row["Duración (min)"])),
            str(int(row["Esfuerzo (1-10)"])),
            dist_txt,
            vel_txt,
            spr_txt,
            str(int(row["FC Promedio (bpm)"])),
            str(int(row["Carga sRPE"])),
            f"{row['Carga TRIMP']:.1f}",
            f"{row['Carga Mecánica']:.1f}"
        ]
        fill_row = idx % 2 == 1
        pdf.set_fill_color(245, 248, 247)
        for v, w in zip(vals, widths):
            align = "L" if w == 39 else "C"
            pdf.cell(w, 6, v, border=1, align=align, fill=fill_row)
        pdf.ln()

    return bytes(pdf.output())

# 7. CARGA INICIAL DE DATOS
df_historial = cargar_datos()

# 8. BARRA LATERAL: LOGO + FORMULARIO DINÁMICO MULTIDEPORTE
with st.sidebar:
    if os.path.exists("logo_lite.png"):
        st.image("logo_lite.png", use_container_width=True)
    else:
        st.markdown("### ⚽ Soccer Buddy LITE")

    if "gh_status" in st.session_state:
        st.caption(st.session_state["gh_status"])

    st.divider()
    st.markdown("### 📝 Registrar Nueva Sesión")

    categorias = [
        "Entrenamiento de Futbol",
        "Salida a correr",
        "Entrenamiento de fuerza",
        "Partido futbol 11",
        "Partido futbol 5"
    ]
    tipo_sesion = st.selectbox("Categoría de Sesión", categorias)

    with st.form("form_registro_multideporte", clear_on_submit=True):
        fecha = st.date_input("Fecha", ahora_cr().date())
        duracion = st.number_input("Duración Total (min)", min_value=1, max_value=300, value=60)
        esfuerzo = st.slider("Esfuerzo Percibido (RPE 1-10)", 1, 10, 7)

        distancia, vel_max, sprints, ritmo_medio = 0.0, 0.0, 0, 0.0

        if tipo_sesion in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
            st.markdown("**Datos Pitch Pulse (Apple Watch):**")
            distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=25.0, value=5.5, step=0.1)
            vel_max = st.number_input("Velocidad Máxima (km/h)", min_value=0.0, max_value=42.0, value=25.0, step=0.1)
            sprints = st.number_input("Sprints Realizados", min_value=0, max_value=120, value=10)

        elif tipo_sesion == "Salida a correr":
            st.markdown("**Datos App Entreno (Apple Watch):**")
            distancia = st.number_input("Distancia Recorrida (km)", min_value=0.1, max_value=45.0, value=5.0, step=0.1)
            ritmo_medio = st.number_input("Ritmo Medio (min/km)", min_value=2.0, max_value=15.0, value=5.15, step=0.05)

        else:
            st.info("🏋️ Entrenamiento de fuerza: se calculará tu carga cardiovascular y desgaste neuromuscular.")

        st.markdown("**Datos Cardiovasculares:**")
        fc_prom = st.number_input("FC Promedio (bpm)", min_value=45, max_value=220, value=148)
        fc_max = st.number_input("FC Máxima (bpm)", min_value=50, max_value=225, value=178)
        calorias = st.number_input("Calorías Activas (kcal)", min_value=0, max_value=3000, value=480)

        if st.form_submit_button("💾 Guardar Sesión", use_container_width=True):
            metricas = calcular_metricas_sesion(
                tipo_sesion, duracion, esfuerzo, fc_prom, fc_max, calorias,
                distancia=distancia, vel_max=vel_max, sprints=sprints, ritmo_medio=ritmo_medio
            )
            nueva_fila = {
                "Fecha": pd.to_datetime(fecha),
                "Tipo Sesión": tipo_sesion,
                "Duración (min)": duracion,
                "Esfuerzo (1-10)": esfuerzo,
                "FC Promedio (bpm)": fc_prom,
                "FC Máxima (bpm)": fc_max,
                "Calorías Activas (kcal)": calorias,
                **metricas
            }
            df_historial = pd.concat([df_historial, pd.DataFrame([nueva_fila])], ignore_index=True)
            guardar_datos(df_historial)
            st.success("¡Sesión guardada y sincronizada!")
            st.rerun()

# 9. CUERPO PRINCIPAL: DASHBOARD DE PREVENCIÓN DE LESIONES
col_titulo, col_pdf = st.columns([3, 1])
with col_titulo:
    st.title("⚽ Soccer Buddy - Versión LITE Pro")
    st.caption("Panel Multideporte de Rendimiento Físico y Prevención de Lesiones (Fútbol • Running • Fuerza)")

if not df_historial.empty:
    stats = calcular_indicadores_fatiga(df_historial)

    with col_pdf:
        st.write("")
        pdf_bytes = generar_reporte_pdf(df_historial, stats)
        st.download_button(
            label="📄 Descargar Reporte PDF",
            data=pdf_bytes,
            file_name=f"Reporte_SoccerBuddy_{ahora_cr().strftime('%Y%m%d')}.pdf",
            mime="application/pdf",
            use_container_width=True
        )

    st.divider()
    st.subheader("🛡️ Semáforo de Riesgo de Lesión y Fatiga (ACWR 7:28 Días)")

    if stats["en_calibracion"]:
        st.info(f"ℹ️ **Modo Calibración ({stats['semanas_reales']} de 4 semanas):** Tu ratio ACWR se está ajustando a las semanas reales que llevas registradas para evitar falsas alertas.")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("ACWR Cardiovascular", f"{stats['acwr_cv']}", help="Relación fatiga cardíaca 7 días vs promedio semanal 28 días (Óptimo: 0.8 - 1.3)")
    c2.metric("ACWR Mecánico / GPS", f"{stats['acwr_mec']}", help="Relación impacto muscular/articular 7 días vs 28 días (Óptimo: 0.8 - 1.3)")
    c3.metric("Monotonía Semanal", f"{stats['monotonia']}", help="Variabilidad de cargas en 7 días. Valores > 2.0 indican falta de días de recuperación.")
    c4.metric("Tensión (Strain)", f"{int(stats['strain'])} UA", help="Estrés acumulado semanal multiplicado por monotonía.")

    peor_acwr = max(stats["acwr_cv"], stats["acwr_mec"])
    if peor_acwr < 0.8:
        color_b, titulo_b, desc_b = "#2980b9", "🔵 CARGA BAJA (Sub-entrenamiento)", "Estás por debajo de tu estímulo habitual. Buen margen para apretar en tu próxima sesión."
    elif peor_acwr <= 1.3:
        color_b, titulo_b, desc_b = "#27ae60", "🟢 ZONA ÓPTIMA (Sweet Spot)", "Equilibrio ideal entre fútbol, carrera y fuerza. Máxima adaptación con mínimo riesgo de lesión."
    elif peor_acwr <= 1.5:
        color_b, titulo_b, desc_b = "#f39c12", "🟡 PRECAUCIÓN (Fatiga Acumulada)", "Tu carga semanal subió rápido. Modera el volumen en pesas o running antes de tu próximo partido."
    else:
        color_b, titulo_b, desc_b = "#c0392b", "🔴 ALERTA ROJA (Riesgo Alto de Sobrecarga)", "Pico brusco de carga aguda. Prioriza sueño, hidratación y una sesión regenerativa."

    st.markdown(f"""
    <div style="background-color:{color_b}; padding:16px; border-radius:8px; text-align:center; margin: 12px 0;">
        <h3 style="color:white !important; margin:0;">{titulo_b}</h3>
        <p style="color:white !important; margin:4px 0 0 0;">{desc_b}</p>
    </div>
    """, unsafe_allow_html=True)

    st.divider()
    st.subheader("📈 Evolución de Carga Multideporte")

    g1, g2 = st.columns(2)
    with g1:
        st.markdown("**Tendencia Diaria: Carga Cardiovascular vs. Mecánica**")
        df_chart1 = stats["diario"].set_index("Fecha")[["Carga TRIMP", "Carga Mecánica"]]
        st.line_chart(df_chart1)

    with g2:
        st.markdown("**Carga Acumulada por Disciplina**")
        df_chart2 = df_historial.groupby("Tipo Sesión")[["Carga TRIMP", "Carga Mecánica"]].sum()
        st.bar_chart(df_chart2)

    st.divider()
    st.subheader("📋 Historial de Sesiones Registradas")
    df_mostrar = df_historial.sort_values("Fecha", ascending=False).copy()
    df_mostrar["Fecha"] = df_mostrar["Fecha"].dt.strftime("%Y-%m-%d")
    st.dataframe(df_mostrar, use_container_width=True, hide_index=True)

    with st.expander("🗑️ Eliminar un registro"):
        opciones_borrar = [
            f"{idx} | {row['Fecha'].strftime('%Y-%m-%d')} - {row['Tipo Sesión']} ({int(row['Duración (min)'])} min)"
            for idx, row in df_historial.sort_values("Fecha", ascending=False).iterrows()
        ]
        seleccion = st.selectbox("Selecciona la sesión a eliminar:", opciones_borrar)
        if st.button("Eliminar sesión seleccionada"):
            idx_borrar = int(seleccion.split(" | ")[0])
            df_historial = df_historial.drop(index=idx_borrar).reset_index(drop=True)
            guardar_datos(df_historial)
            st.success("Registro eliminado.")
            st.rerun()
else:
    st.info("👈 Aún no tienes sesiones registradas. Usa el formulario de la izquierda para ingresar tu primer entrenamiento de fútbol, carrera o fuerza.")
