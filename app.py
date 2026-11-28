import streamlit as st
import pandas as pd
import numpy as np
import os
import io
import base64
import requests
import matplotlib.pyplot as plt
from datetime import datetime, timedelta
from fpdf import FPDF

# 1. Configuración de página y estilos personalizados (Modo Oscuro Puro)
st.set_page_config(page_title="Soccer Buddy LITE", layout="wide", page_icon="⚽")

# Forzar estilos visuales en modo oscuro negro absoluto y barra lateral verde institucional
st.markdown("""
    <style>
        /* Fondo principal de la app (Negro Puro) y barra lateral (Verde Oscuro) */
        .stApp { background-color: #0d0d0d; }
        [data-testid="stSidebar"] { background-color: #031711; }
        
        /* Modificar color de títulos, etiquetas y textos a blanco/crema */
        h1, h2, h3, h4, p, span, label { color: #f5f2eb !important; }
        
        /* Ajustar bordes, textos e inputs de formularios */
        .stSlider, .stNumberInput, .stSelectbox, .stDateInput { color: #f5f2eb; }
        
        /* Fondo de los contenedores de datos (Metrics) para alta visibilidad */
        div[data-testid="stMetricBlock"], div[data-testid="metric-container"] {
            background-color: #07261d;
            border: 1px solid #0d4234;
            border-radius: 8px;
            padding: 12px;
        }
    </style>
""", unsafe_allow_html=True)

# --- PARÁMETROS FISIOLÓGICOS DEL ATLETA ---
DB_FILE = "historial_lite_analytics.xlsx"
FC_MAX_HISTORICA = 195  # Frecuencia cardíaca máxima real
FC_REPOSO = 58          # Frecuencia cardíaca en reposo estimada

COLUMNAS_BASE = [
    "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo Medio (min/km)",
    "Sprints", "Cadencia (spm)", "FC Promedio (bpm)", "FC Máxima (bpm)",
    "Calorías Activas (kcal)", "Carga sRPE", "Carga TRIMP",
    "Carga Mecánica", "Eficiencia CV", "Densidad Sprints (sp/min)",
    "Distancia HSR Est (m)"
]

# --- FUNCIONES DE SINCRONIZACIÓN CON GITHUB ---
def obtener_config_github():
    if "github" in st.secrets:
        token = st.secrets["github"].get("token", "").strip()
        repo = st.secrets["github"].get("repo", "").strip()
        branch = st.secrets["github"].get("branch", "main").strip()
        if token and repo:
            return token, repo, branch
    return None, None, None

def cargar_desde_github():
    token, repo, branch = obtener_config_github()
    if not token or not repo:
        return None, None, "Sin configuración de GitHub en Secrets"
    
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}?ref={branch}"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            sha = data["sha"]
            contenido_bytes = base64.b64decode(data["content"])
            df = pd.read_excel(io.BytesIO(contenido_bytes))
            return df, sha, "OK"
        elif resp.status_code == 404:
            return pd.DataFrame(columns=COLUMNAS_BASE), None, "NUEVO"
        else:
            return None, None, f"Error GitHub ({resp.status_code}): {resp.json().get('message', '')}"
    except Exception as e:
        return None, None, f"Error de conexión: {e}"

def guardar_en_github(df, sha_actual=None, mensaje="Actualización historial Soccer Buddy LITE"):
    # Guardar respaldo local
    df.to_excel(DB_FILE, index=False, engine="openpyxl")
    
    token, repo, branch = obtener_config_github()
    if not token or not repo:
        return False, "No hay credenciales de GitHub configuradas."
    
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    
    # Verificar SHA más reciente por si hubo cambios externos
    try:
        check = requests.get(f"{url}?ref={branch}", headers=headers, timeout=10)
        if check.status_code == 200:
            sha_actual = check.json().get("sha")
    except Exception:
        pass

    buffer = io.BytesIO()
    df.to_excel(buffer, index=False, engine="openpyxl")
    contenido_b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
    
    payload = {
        "message": mensaje,
        "content": contenido_b64,
        "branch": branch
    }
    if sha_actual:
        payload["sha"] = sha_actual
        
    try:
        resp = requests.put(url, headers=headers, json=payload, timeout=15)
        if resp.status_code in [200, 201]:
            return True, "Sincronizado con GitHub"
        else:
            return False, f"Error al subir ({resp.status_code}): {resp.json().get('message', '')}"
    except Exception as e:
        return False, f"Error de red al guardar: {e}"

# --- MOTOR DE CÁLCULO MULTIDEPORTE (ESTILO STATSPORTS) ---
def calcular_metricas_sesion(categoria, duracion, esfuerzo, fc_prom, fc_max, calorias,
                             distancia=0.0, vel_max=0.0, sprints=0, ritmo=0.0, cadencia=0):
    # 1. Carga Subjetiva (sRPE de Foster) - Universal
    carga_srpe = round(duracion * esfuerzo, 1)
    
    # 2. Carga Cardiovascular (TRIMP de Banister por Reserva Cardíaca) - Universal
    hrr = max(0.0, min(1.2, (fc_prom - FC_REPOSO) / (FC_MAX_HISTORICA - FC_REPOSO)))
    carga_trimp = round(duracion * hrr * (0.64 * np.exp(1.92 * hrr)), 1)
    
    # 3. Cargas Mecánicas y Equivalentes GPS según categoría
    if categoria in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        
        # Estimación HSR (High-Speed Running > 19.8 km/h) ajustada por sprints y vel máx
        factor_vel = 1.15 if vel_max >= 26.0 else 1.0
        distancia_hsr = round(((distancia * 1000) * 0.08 + (sprints * 18)) * factor_vel, 1)
        
        # Fútbol 5 tiene mayor densidad de aceleraciones/frenadas por minuto
        factor_espacio = 1.18 if categoria == "Partido futbol 5" else (1.05 if categoria == "Partido futbol 11" else 1.0)
        carga_mecanica = round(((distancia * 95) + (sprints * 14) + (distancia_hsr * 0.15)) * factor_espacio, 1)
        
    elif categoria == "Salida a correr":
        sprints = 0
        densidad_sprints = 0.0
        vel_max = round(60.0 / ritmo, 1) if ritmo > 0 else 0.0
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        
        # Si el ritmo es rápido (< 4:45 min/km), parte del volumen cuenta como HSR
        if 0 < ritmo <= 4.75:
            distancia_hsr = round((distancia * 1000) * 0.25, 1)
        elif 4.75 < ritmo <= 5.30:
            distancia_hsr = round((distancia * 1000) * 0.08, 1)
        else:
            distancia_hsr = 0.0
            
        # Impacto mecánico continuo de carrera en asfalto/exterior
        factor_cadencia = 1.08 if cadencia >= 175 else 1.0
        carga_mecanica = round((distancia * 110 + distancia_hsr * 0.12) * factor_cadencia, 1)
        
    else:  # Entrenamiento de fuerza
        distancia = 0.0
        vel_max = 0.0
        ritmo = 0.0
        sprints = 0
        cadencia = 0
        eficiencia_cv = 0.0
        densidad_sprints = 0.0
        distancia_hsr = 0.0
        
        # Índice de estrés neuromuscular equivalente basado en sRPE y gasto calórico/min
        densidad_cal = (calorias / duracion) if duracion > 0 else 5.0
        carga_mecanica = round((carga_srpe * 0.85) + (densidad_cal * 12), 1)

    return {
        "Distancia (km)": round(distancia, 2),
        "Velocidad Máx (km/h)": round(vel_max, 1),
        "Ritmo Medio (min/km)": round(ritmo, 2),
        "Sprints": int(sprints),
        "Cadencia (spm)": int(cadencia),
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr
    }

# --- GENERADOR DE REPORTE PDF PROFESIONAL ---
def limpiar_texto_pdf(texto):
    """Evita errores de codificación en FPDF eliminando emojis y caracteres fuera de Latin-1."""
    reemplazos = {
        "🟢": "[OPTIMO]", "🟡": "[PRECAUCION]", "🔴": "[PELIGRO]",
        "⚽": "", "🛡️": "", "📊": "", "⚠️": "(!)", "—": "-", "–": "-"
    }
    for k, v in reemplazos.items():
        texto = texto.replace(k, v)
    return texto.encode("latin-1", "ignore").decode("latin-1")

def generar_graficos_pdf(df_diario, df_hist):
    """Genera imágenes PNG temporales en memoria de los gráficos para incrustarlos en el PDF."""
    img_evolucion = io.BytesIO()
    img_categorias = io.BytesIO()

    # Gráfico 1: Evolución de Carga Diaria (TRIMP vs Mecánica)
    fig1, ax1 = plt.subplots(figsize=(8, 3.4), dpi=150)
    fechas_str = df_diario["Fecha"].dt.strftime("%d/%m")
    ax1.bar(fechas_str, df_diario["Carga TRIMP"], color="#1b9e77", alpha=0.85, label="Carga Cardiovascular (TRIMP)")
    ax1.plot(fechas_str, df_diario["Carga Mecánica"], color="#d95f02", marker="o", linewidth=2, label="Carga Mecánica / GPS")
    ax1.set_title("Evolución de Carga Diaria: Cardiovascular vs. Mecánica", fontsize=11, fontweight="bold", color="#111111")
    ax1.set_ylabel("Unidades de Carga (UA)", fontsize=9)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    ax1.legend(loc="upper left", fontsize=8)
    plt.xticks(rotation=45, fontsize=8)
    plt.yticks(fontsize=8)
    plt.tight_layout()
    fig1.savefig(img_evolucion, format="png")
    plt.close(fig1)
    img_evolucion.seek(0)

    # Gráfico 2: Distribución de Carga por Categoría Deportiva
    fig2, ax2 = plt.subplots(figsize=(8, 3.2), dpi=150)
    resumen_cat = df_hist.groupby("Tipo Sesión")[["Carga TRIMP", "Carga Mecánica"]].sum()
    x = np.arange(len(resumen_cat.index))
    width = 0.35
    ax2.bar(x - width/2, resumen_cat["Carga TRIMP"], width, label="TRIMP Acumulado", color="#0d4234")
    ax2.bar(x + width/2, resumen_cat["Carga Mecánica"], width, label="Carga Mecánica Acumulada", color="#27ae60")
    ax2.set_title("Carga Acumulada por Disciplina / Categoría", fontsize=11, fontweight="bold", color="#111111")
    ax2.set_xticks(x)
    ax2.set_xticklabels(resumen_cat.index, fontsize=8)
    ax2.set_ylabel("Carga Total (UA)", fontsize=9)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(fontsize=8)
    plt.yticks(fontsize=8)
    plt.tight_layout()
    fig2.savefig(img_categorias, format="png")
    plt.close(fig2)
    img_categorias.seek(0)

    return img_evolucion, img_categorias

def construir_pdf_reporte(df_hist, df_diario, metricas_resumen):
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Encabezado Institucional
    pdf.set_fill_color(3, 23, 17)  # Verde oscuro institucional
    pdf.rect(0, 0, 210, 28, "F")
    
    if os.path.exists("logo_lite.png"):
        try:
            pdf.image("logo_lite.png", x=10, y=4, h=20)
            pdf.set_xy(38, 7)
        except Exception:
            pdf.set_xy(12, 7)
    else:
        pdf.set_xy(12, 7)

    pdf.set_text_color(245, 242, 235)
    pdf.set_font("Arial", "B", 16)
    pdf.cell(0, 7, "SOCCER BUDDY LITE PRO - REPORTE DE RENDIMIENTO", ln=True)
    pdf.set_x(38 if os.path.exists("logo_lite.png") else 12)
    pdf.set_font("Arial", "", 9)
    fecha_gen = datetime.now().strftime("%d/%m/%Y %H:%M")
    pdf.cell(0, 6, limpiar_texto_pdf(f"Analisis Multideporte y Prevencion de Lesiones | Generado: {fecha_gen}"), ln=True)

    pdf.ln(10)

    # Sección 1: Semáforo de Prevención de Lesiones (ACWR)
    pdf.set_text_color(3, 23, 17)
    pdf.set_font("Arial", "B", 12)
    pdf.cell(0, 8, "1. DIAGNOSTICO DE FATIGA Y RIESGO DE LESION (ACWR 7:28 DIAS)", ln=True)
    
    # Caja de diagnóstico
    pdf.set_fill_color(240, 245, 242)
    pdf.set_draw_color(13, 66, 52)
    pdf.rect(10, pdf.get_y(), 190, 26, "FD")
    
    y_box = pdf.get_y() + 3
    pdf.set_xy(14, y_box)
    pdf.set_font("Arial", "B", 10)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(95, 6, limpiar_texto_pdf(f"ACWR Cardiovascular: {metricas_resumen['acwr_trimp']} - {metricas_resumen['estado_cv']}"))
    pdf.cell(90, 6, limpiar_texto_pdf(f"ACWR Mecanico/GPS: {metricas_resumen['acwr_mec']} - {metricas_resumen['estado_mec']}"), ln=True)
    
    pdf.set_x(14)
    pdf.set_font("Arial", "", 9)
    pdf.cell(62, 6, f"Monotonia Semanal: {metricas_resumen['monotonia']}")
    pdf.cell(62, 6, f"Tension (Strain): {metricas_resumen['strain']} UA")
    pdf.cell(62, 6, f"Carga Aguda (7d): {metricas_resumen['aguda_trimp']} UA", ln=True)
    
    pdf.set_x(14)
    pdf.set_font("Arial", "I", 8)
    pdf.set_text_color(60, 60, 60)
    pdf.multi_cell(182, 4.5, limpiar_texto_pdf(f"Recomendacion: {metricas_resumen['detalle']}"))

    pdf.ln(6)

    # Sección 2: Gráficos de Rendimiento
    pdf.set_text_color(3, 23, 17)
    pdf.set_font("Arial", "B", 12)
    pdf.cell(0, 8, "2. ANALISIS GRAFICO DE CARGAS MULTIDEPORTE", ln=True)

    img_evol, img_cat = generar_graficos_pdf(df_diario, df_hist)
    pdf.image(img_evol, x=12, w=186)
    pdf.ln(3)
    pdf.image(img_cat, x=12, w=186)

    # Sección 3: Tabla Completa de Registros (Nueva Página)
    pdf.add_page()
    pdf.set_text_color(3, 23, 17)
    pdf.set_font("Arial", "B", 12)
    pdf.cell(0, 8, f"3. HISTORIAL COMPLETO DE SESIONES ({len(df_hist)} REGISTROS)", ln=True)
    pdf.ln(2)

    # Encabezados de tabla
    headers = ["Fecha", "Categoria", "Min", "RPE", "Dist(km)", "Vel/Ritmo", "Spr", "FC Pro", "sRPE", "TRIMP", "C.Mec"]
    widths = [20, 42, 11, 10, 16, 22, 11, 14, 14, 15, 15]

    pdf.set_fill_color(3, 23, 17)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Arial", "B", 7.5)
    for h, w in zip(headers, widths):
        pdf.cell(w, 7, h, border=1, align="C", fill=True)
    pdf.ln()

    # Filas de datos (ordenadas de más reciente a más antigua)
    df_tabla = df_hist.sort_values(by="Fecha", ascending=False)
    pdf.set_font("Arial", "", 7)
    fill = False

    for _, row in df_tabla.iterrows():
        if fill:
            pdf.set_fill_color(242, 246, 244)
        else:
            pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(20, 20, 20)

        fecha_txt = pd.to_datetime(row["Fecha"]).strftime("%Y-%m-%d")
        cat_txt = limpiar_texto_pdf(str(row["Tipo Sesión"]))[:23]
        
        if row["Tipo Sesión"] == "Salida a correr" and row.get("Ritmo Medio (min/km)", 0) > 0:
            vel_ritmo = f"{row['Ritmo Medio (min/km)']} m/k"
        elif row.get("Velocidad Máx (km/h)", 0) > 0:
            vel_ritmo = f"{row['Velocidad Máx (km/h)']} km/h"
        else:
            vel_ritmo = "-"

        dist_txt = f"{row['Distancia (km)']}" if row["Distancia (km)"] > 0 else "-"
        spr_txt = f"{int(row['Sprints'])}" if row["Sprints"] > 0 else "-"

        valores = [
            fecha_txt,
            cat_txt,
            str(int(row["Duración (min)"])),
            str(int(row["Esfuerzo (1-10)"])),
            dist_txt,
            vel_ritmo,
            spr_txt,
            str(int(row["FC Promedio (bpm)"])),
            str(row["Carga sRPE"]),
            str(row["Carga TRIMP"]),
            str(row["Carga Mecánica"])
        ]

        for val, w in zip(valores, widths):
            align = "L" if val == cat_txt else "C"
            pdf.cell(w, 6, val, border=1, align=align, fill=True)
        pdf.ln()
        fill = not fill

    return bytes(pdf.output(dest="S"))

# --- INICIALIZACIÓN DE DATOS ---
df_gh, sha_gh, estado_gh = cargar_desde_github()

if df_gh is not None:
    df_historial = df_gh.copy()
    st.session_state["github_sha"] = sha_gh
else:
    if os.path.exists(DB_FILE):
        df_historial = pd.read_excel(DB_FILE)
    else:
        df_historial = pd.DataFrame(columns=COLUMNAS_BASE)

# Asegurar que existan todas las columnas nuevas si se carga un Excel antiguo
for col in COLUMNAS_BASE:
    if col not in df_historial.columns:
        df_historial[col] = 0.0 if col not in ["Fecha", "Tipo Sesión"] else ""

if not df_historial.empty:
    df_historial["Fecha"] = pd.to_datetime(df_historial["Fecha"])

# --- BARRA LATERAL IZQUIERDA: LOGO + FORMULARIO DINÁMICO ---
with st.sidebar:
    logo_path = "logo_lite.png"
    if os.path.exists(logo_path):
        st.image(logo_path, use_container_width=True)
    else:
        st.markdown("## ⚽ Soccer Buddy LITE")
    
    # Indicador de estado de nube
    if estado_gh == "OK":
        st.caption("☁️ Sincronizado con GitHub")
    elif estado_gh == "NUEVO":
        st.caption("☁️ Listo para crear Excel en GitHub")
    else:
        st.warning(f"⚠️ Modo local ({estado_gh})")

    st.divider()
    st.markdown("### 📝 Registrar Nueva Sesión")
    
    # Selector fuera del form para que los campos cambien dinámicamente al instante
    tipo_sesion = st.selectbox(
        "Categoría de Entrenamiento",
        [
            "Entrenamiento de Futbol",
            "Partido futbol 11",
            "Partido futbol 5",
            "Salida a correr",
            "Entrenamiento de fuerza"
        ]
    )
    
    with st.form("form_registro", clear_on_submit=True):
        fecha = st.date_input("Fecha de la Sesión", datetime.today())
        duracion = st.number_input("Duración Total (minutos)", min_value=1, max_value=300, value=60)
        esfuerzo = st.slider("Esfuerzo Percibido (RPE 1-10)", 1, 10, 7)
        
        distancia = 0.0
        vel_max = 0.0
        sprints = 0
        ritmo = 0.0
        cadencia = 0
        
        # Campos dinámicos según fuente (Pitch Pulse vs Apple Watch Entreno)
        if tipo_sesion in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
            st.markdown("**Datos GPS / Pitch Pulse:**")
            distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=25.0, value=5.5, step=0.1)
            vel_max = st.number_input("Velocidad Máxima (km/h)", min_value=0.0, max_value=45.0, value=25.0, step=0.1)
            sprints = st.number_input("Sprints Realizados", min_value=0, max_value=120, value=14)
            
        elif tipo_sesion == "Salida a correr":
            st.markdown("**Datos Apple Watch (Entreno):**")
            distancia = st.number_input("Distancia Recorrida (km)", min_value=0.1, max_value=45.0, value=5.0, step=0.1)
            ritmo = st.number_input("Ritmo Medio (min/km, ej. 5.15)", min_value=2.0, max_value=15.0, value=5.10, step=0.05)
            cadencia = st.number_input("Cadencia Media (pasos/min)", min_value=100, max_value=220, value=168)
            
        else:
            st.info("💪 Modo Fuerza: Se calculará la carga neuromuscular y cardiovascular sin métricas de distancia.")

        st.markdown("**Datos Cardiovasculares (Apple Watch):**")
        fc_prom = st.number_input("FC Promedio (bpm)", min_value=40, max_value=220, value=148)
        fc_max = st.number_input("FC Máxima (bpm)", min_value=40, max_value=220, value=180)
        calorias = st.number_input("Calorías Activas (kcal)", min_value=0, max_value=3000, value=520)
        
        submit = st.form_submit_button("💾 Guardar Sesión")
        
        if submit:
            metricas = calcular_metricas_sesion(
                categoria=tipo_sesion,
                duracion=duracion,
                esfuerzo=esfuerzo,
                fc_prom=fc_prom,
                fc_max=fc_max,
                calorias=calorias,
                distancia=distancia,
                vel_max=vel_max,
                sprints=sprints,
                ritmo=ritmo,
                cadencia=cadencia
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
            ok, msg = guardar_en_github(
                df_historial,
                st.session_state.get("github_sha"),
                f"Nueva sesión: {tipo_sesion} ({fecha})"
            )
            if ok:
                st.success(f"¡Guardado y {msg}!")
            else:
                st.warning(f"Guardado localmente. Aviso nube: {msg}")
            st.rerun()

# --- CUERPO PRINCIPAL (DASHBOARD) ---
st.title("⚽ Soccer Buddy - Versión LITE Pro")
st.subheader("Control Integrado de Carga (Fútbol + Carrera + Fuerza) y Prevención de Lesiones")

if not df_historial.empty:
    df_historial = df_historial.sort_values(by="Fecha").reset_index(drop=True)
    
    # Agrupación diaria para manejar correctamente días con doble sesión (ej. Fuerza AM + Fútbol PM)
    df_diario = df_historial.groupby("Fecha", as_index=False).agg({
        "Carga TRIMP": "sum",
        "Carga sRPE": "sum",
        "Carga Mecánica": "sum",
        "Distancia (km)": "sum",
        "Distancia HSR Est (m)": "sum"
    }).sort_values("Fecha")
    
    ultima_fecha = df_diario["Fecha"].max()
    
    # Cálculo de Cargas Aguda (7 días) y Crónica (28 días)
    aguda_trimp = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=7))]["Carga TRIMP"].sum()
    cronica_trimp = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=28))]["Carga TRIMP"].sum() / 4.0
    acwr_trimp = round(aguda_trimp / cronica_trimp, 2) if cronica_trimp > 0 else 0.0
    
    aguda_mec = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=7))]["Carga Mecánica"].sum()
    cronica_mec = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=28))]["Carga Mecánica"].sum() / 4.0
    acwr_mec = round(aguda_mec / cronica_mec, 2) if cronica_mec > 0 else 0.0

    # Cálculo de Monotonía y Tensión (Strain) de los últimos 7 días
    rango_7d = pd.date_range(end=ultima_fecha, periods=7)
    cargas_7d = df_diario.set_index("Fecha").reindex(rango_7d, fill_value=0)["Carga sRPE"]
    media_7d = cargas_7d.mean()
    std_7d = cargas_7d.std()
    monotonia = round(media_7d / std_7d, 2) if std_7d > 0 else 0.0
    strain = round(cargas_7d.sum() * monotonia, 0)

    # Clasificación del Semáforo Global
    acwr_ref = max(acwr_trimp, acwr_mec)
    if acwr_ref < 0.8:
        estado_semaforo = "🟢 BAJO (Sub-entrenamiento / Descarga)"
        color_banner = "#2ecc71"
        detalle_semaforo = "Carga semanal por debajo de tu base crónica. Ideal tras competición exigente, pero mantén estímulos para no perder forma."
    elif 0.8 <= acwr_ref <= 1.3:
        estado_semaforo = "🟢 ÓPTIMO (Zona Dulce de Adaptación)"
        color_banner = "#27ae60"
        detalle_semaforo = "Equilibrio ideal entre tus sesiones de fútbol, carrera y fuerza. Riesgo mínimo de lesión estructural."
    elif 1.3 < acwr_ref <= 1.5:
        estado_semaforo = "🟡 PRECAUCIÓN (Alerta de Fatiga Acumulada)"
        color_banner = "#f1c40f"
        detalle_semaforo = "Pico de carga detectado entre tus sesiones semanales. Prioriza recuperación antes del próximo partido."
    else:
        estado_semaforo = "🔴 PELIGRO (Riesgo Alto de Sobrecarga)"
        color_banner = "#e74c3c"
        detalle_semaforo = "Incremento brusco de carga aguda frente a tu historial de 28 días. Reduce volumen de carrera/pesas y enfócate en regeneración."

    estado_cv_txt = "Optimo" if 0.8 <= acwr_trimp <= 1.3 else ("Bajo" if acwr_trimp < 0.8 else "Alto")
    estado_mec_txt = "Optimo" if 0.8 <= acwr_mec <= 1.3 else ("Bajo" if acwr_mec < 0.8 else "Alto")

    # --- BOTÓN DE DESCARGA DE REPORTE PDF ---
    resumen_pdf = {
        "acwr_trimp": acwr_trimp,
        "acwr_mec": acwr_mec,
        "estado_cv": estado_cv_txt,
        "estado_mec": estado_mec_txt,
        "monotonia": monotonia,
        "strain": int(strain),
        "aguda_trimp": round(aguda_trimp, 1),
        "detalle": detalle_semaforo
    }

    col_title, col_btn = st.columns([3, 1])
    with col_title:
        st.write("### 🛡️ Semáforo Integrado de Riesgo de Lesión")
    with col_btn:
        pdf_bytes = construir_pdf_reporte(df_historial, df_diario, resumen_pdf)
        st.download_button(
            label="📄 Descargar Reporte PDF",
            data=pdf_bytes,
            file_name=f"Soccer_Buddy_Reporte_{datetime.now().strftime('%Y%m%d')}.pdf",
            mime="application/pdf",
            use_container_width=True
        )

    st.markdown(f"""
    <div style="background-color:{color_banner}; padding:18px; border-radius:10px; text-align:center; margin-bottom: 15px;">
        <h2 style="color:white !important; margin:0; font-weight:bold;">ACWR Cardiovascular: {acwr_trimp} | ACWR Mecánico: {acwr_mec}</h2>
        <h4 style="color:white !important; margin:6px 0 0 0;">{estado_semaforo}</h4>
    </div>
    """, unsafe_allow_html=True)
    st.caption(f"ℹ️ *{detalle_semaforo}*")

    # Tarjetas de indicadores de fatiga
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Carga Aguda (7d TRIMP)", f"{round(aguda_trimp, 1)} UA")
    k2.metric("Carga Mecánica (7d)", f"{round(aguda_mec, 1)} UA", help="Combina impacto de fútbol, carrera y carga neuromuscular de fuerza.")
    k3.metric("Índice Monotonía", f"{monotonia}", help="Valores > 2.0 indican falta de días de recuperación real entre sesiones.")
    k4.metric("Tensión Semanal (Strain)", f"{int(strain)} UA", help="Producto de la carga semanal por la monotonía.")

    st.divider()

    # Gráficos de Evolución y Distribución por Categoría
    st.write("### 📈 Evolución de Carga y Distribución por Disciplina")
    g1, g2 = st.columns(2)
    
    with g1:
        st.markdown("**Tendencia Diaria: Carga Cardiovascular vs. Mecánica**")
        chart_df = df_diario.set_index("Fecha")[["Carga TRIMP", "Carga Mecánica"]]
        st.line_chart(chart_df, color=["#27ae60", "#f39c12"])
        
    with g2:
        st.markdown("**Carga Acumulada por Categoría**")
        cat_df = df_historial.groupby("Tipo Sesión")[["Carga TRIMP", "Carga Mecánica"]].sum()
        st.bar_chart(cat_df, color=["#1abc9c", "#e67e22"])

    st.divider()

    # Último registro detallado
    st.write("### 📊 Resumen de la Última Sesión Registrada")
    ultima = df_historial.iloc[-1]
    u1, u2, u3, u4 = st.columns(4)
    u1.metric("Categoría", ultima["Tipo Sesión"])
    u2.metric("Carga TRIMP", f"{ultima['Carga TRIMP']}")
    u3.metric("Carga Mecánica", f"{ultima['Carga Mecánica']}")
    u4.metric("Distancia HSR Est.", f"{int(ultima['Distancia HSR Est (m)'])} m")

    st.divider()

    # Historial y Gestión de Registros
    st.write("### 📋 Historial Completo de Entrenamientos")
    df_mostrar = df_historial.sort_values(by="Fecha", ascending=False).copy()
    df_mostrar["Fecha"] = df_mostrar["Fecha"].dt.strftime("%Y-%m-%d")
    st.dataframe(df_mostrar, use_container_width=True, hide_index=True)

    with st.expander("🗑️ Eliminar un registro"):
        opciones_borrar = [
            f"{idx} | {row['Fecha'].strftime('%Y-%m-%d')} - {row['Tipo Sesión']} ({row['Duración (min)']} min)"
            for idx, row in df_historial.iterrows()
        ]
        seleccion = st.selectbox("Selecciona la sesión a eliminar:", opciones_borrar[::-1])
        if st.button("Eliminar Registro Seleccionado"):
            idx_borrar = int(seleccion.split(" | ")[0])
            df_historial = df_historial.drop(index=idx_borrar).reset_index(drop=True)
            ok, msg = guardar_en_github(
                df_historial,
                st.session_state.get("github_sha"),
                "Registro eliminado desde Soccer Buddy LITE"
            )
            st.success("Registro eliminado.")
            st.rerun()
else:
    st.info("👈 Registra tu primera sesión en el panel izquierdo (Fútbol, Carrera o Fuerza) para activar el análisis de fatiga y prevención de lesiones.")
