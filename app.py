import streamlit as st
import pandas as pd
import numpy as np
import os
import io
import base64
import requests
import re
from datetime import datetime, timedelta, timezone
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from fpdf import FPDF

# ---------------------------------------------------------
# 1. CONFIGURACIÓN DE PÁGINA Y ESTILOS (MODO OSCURO PURO)
# ---------------------------------------------------------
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
    </style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------
# 2. PARÁMETROS FISIOLÓGICOS Y CONSTANTES
# ---------------------------------------------------------
DB_FILE = "historial_lite_analytics.xlsx"
FC_MAX_HISTORICA = 195
FC_REPOSO = 58
TZ_CR = timezone(timedelta(hours=-6))

CATEGORIAS = [
    "⚽ Entrenamiento de Futbol",
    "🏟️ Partido futbol 11",
    "👟 Partido futbol 5",
    "🏃 Salida a correr",
    "🏋️ Entrenamiento de fuerza"
]

COLUMNAS_BASE = [
    "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo Medio (min/km)",
    "Sprints", "FC Promedio (bpm)", "FC Máxima (bpm)", "Calorías Activas (kcal)",
    "Carga sRPE", "Carga TRIMP", "Carga Mecánica",
    "Eficiencia CV", "Densidad Sprints (sp/min)", "Distancia HSR Est (m)"
]

# ---------------------------------------------------------
# 3. FUNCIONES DE LIMPIEZA Y RESCATE DE CATEGORÍAS
# ---------------------------------------------------------
def limpiar_texto_pdf(texto):
    if pd.isna(texto):
        return ""
    s = str(texto)
    reemplazos = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u", "ñ": "n",
        "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U", "Ü": "U", "Ñ": "N"
    }
    for k, v in reemplazos.items():
        s = s.replace(k, v)
    s = re.sub(r'[^A-Za-z0-9\s\-\/\(\)\.:]', '', s).strip()
    return s

def rescatar_categoria_fila(row):
    val = ""
    for col in ["Tipo Sesión", "Tipo Sesion", "Categoria", "Categoría"]:
        if col in row.index and pd.notna(row[col]):
            cand = str(row[col]).strip()
            if cand and cand.lower() not in ["nan", "none", "-", "n/a", ""]:
                val = cand
                break
    if not val:
        dist = float(row.get("Distancia (km)", 0) or 0)
        sprints = float(row.get("Sprints", 0) or 0)
        if dist == 0:
            val = "Entrenamiento de fuerza"
        elif sprints == 0:
            val = "Salida a correr"
        else:
            val = "Entrenamiento de Futbol"
    return limpiar_texto_pdf(val)

# ---------------------------------------------------------
# 4. CONEXIÓN Y SINCRONIZACIÓN CON GITHUB
# ---------------------------------------------------------
def obtener_config_github():
    try:
        if "github" in st.secrets:
            token = st.secrets["github"].get("token", "").strip()
            repo = st.secrets["github"].get("repo", "").strip()
            branch = st.secrets["github"].get("branch", "main").strip()
            if token and repo:
                return token, repo, branch
    except Exception:
        pass
    return None, None, None

def cargar_datos():
    token, repo, branch = obtener_config_github()
    df = None
    estado_nube = "local"

    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}?ref={branch}"
        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json"
        }
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code == 200:
                contenido_b64 = resp.json().get("content", "")
                bytes_excel = base64.b64decode(contenido_b64)
                df = pd.read_excel(io.BytesIO(bytes_excel), engine="openpyxl")
                df.to_excel(DB_FILE, index=False, engine="openpyxl")
                estado_nube = "sincronizado"
            elif resp.status_code == 404:
                estado_nube = "nuevo_en_nube"
            else:
                estado_nube = f"error_{resp.status_code}"
        except Exception:
            estado_nube = "error_conexion"

    if df is None:
        if os.path.exists(DB_FILE):
            df = pd.read_excel(DB_FILE, engine="openpyxl")
        else:
            df = pd.DataFrame(columns=COLUMNAS_BASE)

    if not df.empty:
        df["Tipo Sesión"] = df.apply(rescatar_categoria_fila, axis=1)
        for col in COLUMNAS_BASE:
            if col not in df.columns:
                df[col] = 0.0 if col not in ["Fecha", "Tipo Sesión"] else ""
        df["Fecha"] = pd.to_datetime(df["Fecha"])
    else:
        df = pd.DataFrame(columns=COLUMNAS_BASE)

    return df, estado_nube

def guardar_datos(df):
    df.to_excel(DB_FILE, index=False, engine="openpyxl")
    token, repo, branch = obtener_config_github()
    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json"
        }
        try:
            sha = None
            get_resp = requests.get(f"{url}?ref={branch}", headers=headers, timeout=10)
            if get_resp.status_code == 200:
                sha = get_resp.json().get("sha")

            with open(DB_FILE, "rb") as f:
                contenido_b64 = base64.b64encode(f.read()).decode("utf-8")

            payload = {
                "message": f"Actualizacion Soccer Buddy LITE - {datetime.now(TZ_CR).strftime('%Y-%m-%d %H:%M')}",
                "content": contenido_b64,
                "branch": branch
            }
            if sha:
                payload["sha"] = sha

            put_resp = requests.put(url, headers=headers, json=payload, timeout=15)
            return put_resp.status_code in [200, 201]
        except Exception:
            return False
    return True

df_historial, estado_github = cargar_datos()

# ---------------------------------------------------------
# 5. MOTOR DE CÁLCULO MULTIDEPORTE
# ---------------------------------------------------------
def calcular_metricas_sesion(categoria_limpia, duracion, esfuerzo, fc_prom, fc_max, calorias,
                             distancia=0.0, vel_max=0.0, ritmo=0.0, sprints=0):
    carga_srpe = round(duracion * esfuerzo, 1)

    reserva_fc = max(0.0, min(1.2, (fc_prom - FC_REPOSO) / max(1, (FC_MAX_HISTORICA - FC_REPOSO))))
    carga_trimp = round(duracion * reserva_fc * (0.64 * np.exp(1.92 * reserva_fc)), 1)

    cat_low = categoria_limpia.lower()

    if "futbol" in cat_low:
        if "5" in cat_low:
            factor_tipo = 1.18
            pct_hsr = 0.08
        elif "11" in cat_low:
            factor_tipo = 1.12
            pct_hsr = 0.12
        else:
            factor_tipo = 1.00
            pct_hsr = 0.10

        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        distancia_hsr_est = round((distancia * 1000) * pct_hsr, 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0

        carga_mecanica = round(((distancia * 55.0) + (sprints * 14.0) + (carga_srpe * 0.25)) * factor_tipo, 1)
        ritmo_guardado = round(duracion / distancia, 2) if distancia > 0 else 0.0
        vel_guardada = round(vel_max, 1)

    elif "correr" in cat_low:
        vel_guardada = round(60.0 / ritmo, 1) if ritmo > 0 else 0.0
        ritmo_guardado = round(ritmo, 2)
        densidad_sprints = 0.0
        pct_hsr_carrera = 0.20 if (0 < ritmo <= 4.30) else (0.08 if (0 < ritmo <= 5.15) else 0.02)
        distancia_hsr_est = round((distancia * 1000) * pct_hsr_carrera, 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0

        factor_ritmo = 1.25 if (0 < ritmo <= 4.30) else (1.05 if (0 < ritmo <= 5.30) else 0.85)
        carga_mecanica = round((distancia * 45.0 * factor_ritmo) + (carga_srpe * 0.15), 1)

    else:  # Entrenamiento de fuerza
        distancia = 0.0
        vel_guardada = 0.0
        ritmo_guardado = 0.0
        sprints = 0
        densidad_sprints = 0.0
        distancia_hsr_est = 0.0
        eficiencia_cv = round(calorias / fc_prom, 2) if fc_prom > 0 else 0.0

        carga_mecanica = round(carga_srpe * 0.45, 1)

    return {
        "Distancia (km)": round(distancia, 2),
        "Velocidad Máx (km/h)": vel_guardada,
        "Ritmo Medio (min/km)": ritmo_guardado,
        "Sprints": int(sprints),
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr_est
    }

# ---------------------------------------------------------
# 6. GENERADOR DE REPORTE PDF CON GRÁFICOS Y TABLA
# ---------------------------------------------------------
def generar_pdf_reporte(df_ordenado, acwr_cv, acwr_mec, monotonia, strain, carga_aguda_7d, estado_txt, detalle_txt):
    fig1, ax1 = plt.subplots(figsize=(8.5, 3.0), dpi=160)
    df_diario = df_ordenado.groupby(df_ordenado["Fecha"].dt.strftime("%d/%m")).agg({
        "Carga TRIMP": "sum",
        "Carga Mecánica": "sum"
    })
    fechas_lbl = list(df_diario.index)
    x_pos = np.arange(len(fechas_lbl))

    ax1.bar(x_pos, df_diario["Carga TRIMP"], color="#27ae60", alpha=0.85, width=0.5, label="Carga Cardiovascular (TRIMP)")
    ax1.plot(x_pos, df_diario["Carga Mecánica"], color="#d35400", marker="o", linewidth=2.2, label="Carga Mecanica / GPS")
    ax1.set_xticks(x_pos)
    ax1.set_xticklabels(fechas_lbl, rotation=30, ha="right", fontsize=8)
    ax1.set_ylabel("Unidades de Carga (UA)", fontsize=8.5)
    ax1.set_title("Evolucion de Carga Diaria: Cardiovascular vs. Mecanica", fontsize=10, fontweight="bold")
    ax1.legend(loc="upper left", fontsize=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    plt.tight_layout()
    buf_graf1 = io.BytesIO()
    fig1.savefig(buf_graf1, format="png")
    plt.close(fig1)
    buf_graf1.seek(0)

    fig2, ax2 = plt.subplots(figsize=(8.5, 2.8), dpi=160)
    df_cat = df_ordenado.groupby("Tipo Sesión").agg({
        "Carga TRIMP": "sum",
        "Carga Mecánica": "sum"
    })
    cats_lbl = [limpiar_texto_pdf(c) for c in df_cat.index]
    x_cat = np.arange(len(cats_lbl))
    ancho = 0.35

    ax2.bar(x_cat - ancho/2, df_cat["Carga TRIMP"], width=ancho, color="#145a32", label="TRIMP Acumulado")
    ax2.bar(x_cat + ancho/2, df_cat["Carga Mecánica"], width=ancho, color="#2ecc71", label="Carga Mecanica Acumulada")
    ax2.set_xticks(x_cat)
    ax2.set_xticklabels(cats_lbl, rotation=12, ha="center", fontsize=8)
    ax2.set_ylabel("Carga Total (UA)", fontsize=8.5)
    ax2.set_title("Carga Acumulada por Disciplina / Categoria", fontsize=10, fontweight="bold")
    ax2.legend(loc="upper right", fontsize=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    plt.tight_layout()
    buf_graf2 = io.BytesIO()
    fig2.savefig(buf_graf2, format="png")
    plt.close(fig2)
    buf_graf2.seek(0)

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    pdf.set_fill_color(3, 23, 17)
    pdf.rect(0, 0, 210, 28, "F")
    if os.path.exists("logo_lite.png"):
        try:
            pdf.image("logo_lite.png", x=8, y=4, w=20)
        except Exception:
            pass

    pdf.set_text_color(245, 242, 235)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_xy(32, 7)
    pdf.cell(0, 7, "SOCCER BUDDY LITE PRO - REPORTE DE RENDIMIENTO", ln=True)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_x(32)
    hora_reporte = datetime.now(TZ_CR).strftime("%d/%m/%Y %H:%M")
    pdf.cell(0, 5, f"Analisis Multideporte y Prevencion de Lesiones | Generado: {hora_reporte}", ln=True)

    pdf.set_y(33)
    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "1. DIAGNOSTICO DE FATIGA Y RIESGO DE LESION (ACWR 7:28 DIAS)", ln=True)

    pdf.set_fill_color(242, 246, 244)
    pdf.set_draw_color(180, 200, 190)
    y_box = pdf.get_y()
    pdf.rect(10, y_box, 190, 24, "DF")

    pdf.set_xy(13, y_box + 2)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(92, 6, f"ACWR Cardiovascular: {acwr_cv} ({limpiar_texto_pdf(estado_txt)})")
    pdf.cell(92, 6, f"ACWR Mecanico/GPS: {acwr_mec}", ln=True)

    pdf.set_x(13)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(62, 6, f"Monotonia Semanal: {monotonia}")
    pdf.cell(62, 6, f"Tension (Strain): {int(strain)} UA")
    pdf.cell(62, 6, f"Carga Aguda (7d): {round(carga_aguda_7d, 1)} UA", ln=True)

    pdf.set_x(13)
    pdf.set_font("Helvetica", "I", 8.5)
    pdf.multi_cell(184, 4.5, f"Recomendacion: {limpiar_texto_pdf(detalle_txt)}")

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "2. ANALISIS GRAFICO DE CARGAS MULTIDEPORTE", ln=True)
    pdf.image(buf_graf1, x=12, w=186)
    pdf.ln(2)
    pdf.image(buf_graf2, x=12, w=186)

    pdf.add_page()
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, f"3. HISTORIAL COMPLETO DE SESIONES ({len(df_ordenado)} REGISTROS)", ln=True)

    headers = ["Fecha", "Categoria", "Min", "RPE", "Dist(km)", "Vel/Ritmo", "Spr", "FC Pro", "sRPE", "TRIMP", "C.Mec"]
    widths = [21, 43, 11, 10, 15, 22, 10, 14, 14, 15, 15]

    pdf.set_fill_color(3, 23, 17)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.5)
    for h, w in zip(headers, widths):
        pdf.cell(w, 7, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.5)
    df_desc = df_ordenado.sort_values(by="Fecha", ascending=False)

    for _, r in df_desc.iterrows():
        cat_txt = limpiar_texto_pdf(r.get("Tipo Sesión", ""))[:24]
        dist_val = float(r.get("Distancia (km)", 0) or 0)
        dist_txt = f"{dist_val:.1f}" if dist_val > 0 else "-"

        if "correr" in cat_txt.lower() and float(r.get("Ritmo Medio (min/km)", 0) or 0) > 0:
            vr_txt = f"{float(r['Ritmo Medio (min/km)']):.2f} m/k"
        elif float(r.get("Velocidad Máx (km/h)", 0) or 0) > 0:
            vr_txt = f"{float(r['Velocidad Máx (km/h)']):.1f} km/h"
        else:
            vr_txt = "-"

        spr_val = int(r.get("Sprints", 0) or 0)
        spr_txt = str(spr_val) if spr_val > 0 else "-"

        fila_vals = [
            r["Fecha"].strftime("%Y-%m-%d"),
            cat_txt,
            str(int(r.get("Duración (min)", 0) or 0)),
            str(int(r.get("Esfuerzo (1-10)", 0) or 0)),
            dist_txt,
            vr_txt,
            spr_txt,
            str(int(r.get("FC Promedio (bpm)", 0) or 0)),
            str(int(r.get("Carga sRPE", 0) or 0)),
            f"{float(r.get('Carga TRIMP', 0) or 0):.1f}",
            f"{float(r.get('Carga Mecánica', 0) or 0):.1f}"
        ]
        for val, w in zip(fila_vals, widths):
            align = "L" if w == 43 else "C"
            pdf.cell(w, 6, val, border=1, align=align)
        pdf.ln()

    salida = pdf.output(dest="S")
    if isinstance(salida, str):
        return salida.encode("latin-1")
    return bytes(salida)

# ---------------------------------------------------------
# 7. BARRA LATERAL IZQUIERDA (FORMULARIO DINÁMICO)
# ---------------------------------------------------------
with st.sidebar:
    if os.path.exists("logo_lite.png"):
        st.image("logo_lite.png", use_container_width=True)

    if estado_github == "sincronizado":
        st.success("☁️ Sincronizado con GitHub")
    elif estado_github == "nuevo_en_nube":
        st.info("☁️ Listo para crear Excel en GitHub")
    elif estado_github == "local":
        st.warning("⚠️ Modo local (Revisa Secrets)")
    else:
        st.error(f"⚠️ Error nube ({estado_github})")

    st.divider()
    st.markdown("### 📝 Registrar Nueva Sesión")

    categoria_sel = st.selectbox("Categoría de Entrenamiento", CATEGORIAS)
    cat_limpia_sel = limpiar_texto_pdf(categoria_sel)

    with st.form("form_registro", clear_on_submit=True):
        fecha = st.date_input("Fecha de la Sesión", datetime.now(TZ_CR).date())
        duracion = st.number_input("Duración Total (minutos)", min_value=1, max_value=300, value=60)
        esfuerzo = st.slider("Esfuerzo Percibido (RPE 1-10)", 1, 10, 7)

        distancia = 0.0
        vel_max = 0.0
        ritmo = 0.0
        sprints = 0

        if "futbol" in cat_limpia_sel.lower():
            st.markdown("**Métricas GPS (Pitch Pulse):**")
            distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=25.0, value=5.5, step=0.1)
            vel_max = st.number_input("Velocidad Máxima (km/h)", min_value=0.0, max_value=45.0, value=25.0, step=0.1)
            sprints = st.number_input("Sprints Realizados", min_value=0, max_value=120, value=12)
        elif "correr" in cat_limpia_sel.lower():
            st.markdown("**Métricas Carrera (App Entreno):**")
            distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=45.0, value=5.0, step=0.1)
            ritmo = st.number_input("Ritmo Medio (min/km)", min_value=0.0, max_value=15.0, value=5.10, step=0.05)
        else:
            st.info("🏋️ Sesión de Fuerza: se calculará carga neuromuscular y cardiovascular sin distancia GPS.")

        st.markdown("**Métricas Cardiovasculares (Apple Watch):**")
        fc_prom = st.number_input("FC Promedio (bpm)", min_value=40, max_value=220, value=148)
        fc_max = st.number_input("FC Máxima (bpm)", min_value=40, max_value=220, value=178)
        calorias = st.number_input("Calorías Activas (kcal)", min_value=0, max_value=3000, value=480)

        submit = st.form_submit_button("💾 Guardar Sesión")

        if submit:
            metricas = calcular_metricas_sesion(
                cat_limpia_sel, duracion, esfuerzo, fc_prom, fc_max, calorias,
                distancia=distancia, vel_max=vel_max, ritmo=ritmo, sprints=sprints
            )
            nueva_fila = {
                "Fecha": pd.to_datetime(fecha),
                "Tipo Sesión": cat_limpia_sel,
                "Duración (min)": duracion,
                "Esfuerzo (1-10)": esfuerzo,
                "Distancia (km)": metricas["Distancia (km)"],
                "Velocidad Máx (km/h)": metricas["Velocidad Máx (km/h)"],
                "Ritmo Medio (min/km)": metricas["Ritmo Medio (min/km)"],
                "Sprints": metricas["Sprints"],
                "FC Promedio (bpm)": fc_prom,
                "FC Máxima (bpm)": fc_max,
                "Calorías Activas (kcal)": calorias,
                "Carga sRPE": metricas["Carga sRPE"],
                "Carga TRIMP": metricas["Carga TRIMP"],
                "Carga Mecánica": metricas["Carga Mecánica"],
                "Eficiencia CV": metricas["Eficiencia CV"],
                "Densidad Sprints (sp/min)": metricas["Densidad Sprints (sp/min)"],
                "Distancia HSR Est (m)": metricas["Distancia HSR Est (m)"]
            }
            df_historial = pd.concat([df_historial, pd.DataFrame([nueva_fila])], ignore_index=True)
            guardar_datos(df_historial)
            st.success("¡Sesión guardada y sincronizada!")
            st.rerun()

# ---------------------------------------------------------
# 8. DASHBOARD PRINCIPAL
# ---------------------------------------------------------
st.title("⚽ Soccer Buddy - Versión LITE Pro")
st.caption("Monitor Multideporte (Fútbol, Carrera & Fuerza) | Prevención de Lesiones estilo GPS")

if not df_historial.empty:
    df_historial = df_historial.sort_values(by="Fecha").reset_index(drop=True)
    ultima_fecha = df_historial["Fecha"].max()
    primera_fecha = df_historial["Fecha"].min()

    dias_historial = max(1, (ultima_fecha - primera_fecha).days + 1)
    semanas_reales = min(4.0, max(1.0, dias_historial / 7.0))

    df_7d = df_historial[df_historial["Fecha"] >= (ultima_fecha - timedelta(days=6))]
    df_28d = df_historial[df_historial["Fecha"] >= (ultima_fecha - timedelta(days=27))]

    aguda_trimp = df_7d["Carga TRIMP"].sum()
    cronica_trimp = (df_28d["Carga TRIMP"].sum() / semanas_reales) if not df_28d.empty else 1.0
    acwr_cv = round(aguda_trimp / cronica_trimp, 2) if cronica_trimp > 0 else 0.0

    aguda_mec = df_7d["Carga Mecánica"].sum()
    cronica_mec = (df_28d["Carga Mecánica"].sum() / semanas_reales) if not df_28d.empty else 1.0
    acwr_mec = round(aguda_mec / cronica_mec, 2) if cronica_mec > 0 else 0.0

    rango_7_dias = pd.date_range(end=ultima_fecha, periods=7)
    cargas_diarias_7d = (
        df_7d.groupby(df_7d["Fecha"].dt.normalize())["Carga TRIMP"]
        .sum()
        .reindex(rango_7_dias, fill_value=0.0)
    )
    media_7d = cargas_diarias_7d.mean()
    std_7d = cargas_diarias_7d.std(ddof=0)
    monotonia = round(media_7d / std_7d, 2) if std_7d > 0 else 0.0
    strain = round(aguda_trimp * monotonia, 1)

    acwr_ref = max(acwr_cv, acwr_mec)
    if acwr_ref < 0.8:
        estado_txt = "BAJO (Sub-entrenamiento)"
        color_banner = "#2980b9"
        detalle_txt = "Carga por debajo de tu base habitual. Riesgo de fatiga bajo, ideal en semanas de descarga."
    elif 0.8 <= acwr_ref <= 1.3:
        estado_txt = "OPTIMO (Zona Dulce)"
        color_banner = "#27ae60"
        detalle_txt = "Equilibrio ideal entre futbol, carrera y fuerza. Estimulo positivo con minimo riesgo de lesion."
    elif 1.3 < acwr_ref <= 1.5:
        estado_txt = "MODERADO (Precaucion)"
        color_banner = "#f39c12"
        detalle_txt = "Subida rapida de carga semanal. Vigila sobrecargas musculares antes de tu proximo partido."
    else:
        estado_txt = "ALTO (Riesgo de Sobrecarga)"
        color_banner = "#c0392b"
        detalle_txt = "Incremento brusco de carga aguda frente a tu historial. Prioriza recuperacion y baja volumen."

    col_tit, col_btn = st.columns([3, 1])
    with col_tit:
        st.subheader("🛡️ Semáforo Integrado de Prevención de Lesiones")
    with col_btn:
        pdf_bytes = generar_pdf_reporte(
            df_historial, acwr_cv, acwr_mec, monotonia, strain, aguda_trimp, estado_txt, detalle_txt
        )
        st.download_button(
            label="📄 Descargar Reporte PDF",
            data=pdf_bytes,
            file_name=f"Reporte_SoccerBuddy_{datetime.now(TZ_CR).strftime('%Y%m%d')}.pdf",
            mime="application/pdf",
            use_container_width=True
        )

    st.markdown(f"""
    <div style="background-color:{color_banner}; padding:16px; border-radius:10px; text-align:center; margin-bottom: 12px;">
        <h3 style="color:white !important; margin:0;">ACWR Cardiovascular: {acwr_cv} &nbsp;|&nbsp; ACWR Mecánico/GPS: {acwr_mec}</h3>
        <h4 style="color:white !important; margin:6px 0 0 0;">Estado: {estado_txt}</h4>
    </div>
    """, unsafe_allow_html=True)

    if dias_historial < 28:
        st.info(f"ℹ️ **Fase de Calibración ({dias_historial} días registrados):** El ACWR se está calculando sobre {semanas_reales:.1f} semanas reales mientras completas tus primeros 28 días.")
    st.caption(f"💡 *{detalle_txt}*")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Carga Aguda (7d)", f"{round(aguda_trimp, 1)} UA")
    k2.metric("Monotonía Semanal", f"{monotonia}", help="Valores > 2.0 indican falta de días reales de recuperación.")
    k3.metric("Tensión (Strain)", f"{int(strain)} UA")
    k4.metric("Sesiones Totales", f"{len(df_historial)}")

    st.divider()

    st.subheader("📈 Evolución de Carga y Distribución por Disciplina")
    g1, g2 = st.columns(2)

    with g1:
        st.markdown("**Tendencia Diaria (TRIMP vs. Carga Mecánica)**")
        df_chart_dia = df_historial.groupby(df_historial["Fecha"].dt.strftime("%Y-%m-%d"))[
            ["Carga TRIMP", "Carga Mecánica"]
        ].sum()
        st.line_chart(df_chart_dia)

    with g2:
        st.markdown("**Carga Acumulada por Categoría**")
        df_chart_cat = df_historial.groupby("Tipo Sesión")[["Carga TRIMP", "Carga Mecánica"]].sum()
        st.bar_chart(df_chart_cat)

    st.divider()

    st.subheader("📋 Historial de Sesiones Registradas")
    cols_vista = [
        "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
        "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo Medio (min/km)",
        "Sprints", "FC Promedio (bpm)", "Carga sRPE", "Carga TRIMP", "Carga Mecánica"
    ]
    df_tabla = df_historial[cols_vista].sort_values(by="Fecha", ascending=False).copy()
    df_tabla["Fecha"] = df_tabla["Fecha"].dt.strftime("%Y-%m-%d")
    st.dataframe(df_tabla, use_container_width=True, hide_index=True)

    with st.expander("🗑️ Eliminar un registro"):
        opciones_borrar = [
            f"{idx} | {row['Fecha'].strftime('%Y-%m-%d')} - {row['Tipo Sesión']} ({int(row['Duración (min)'])} min)"
            for idx, row in df_historial.iterrows()
        ]
        seleccion_borrar = st.selectbox("Selecciona la sesión a eliminar:", opciones_borrar)
        if st.button("Eliminar Registro Seleccionado"):
            idx_borrar = int(seleccion_borrar.split(" | ")[0])
            df_historial = df_historial.drop(index=idx_borrar).reset_index(drop=True)
            guardar_datos(df_historial)
            st.success("Registro eliminado y sincronizado con GitHub.")
            st.rerun()

else:
    st.info("👈 Registra tu primera sesión de fútbol, carrera o fuerza en el menú lateral para activar el panel de prevención de lesiones.")
