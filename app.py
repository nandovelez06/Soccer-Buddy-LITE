import streamlit as st
import pandas as pd
import numpy as np
import os
import io
import base64
import requests
from datetime import datetime, timedelta

# 1. Configuración de página y estilos personalizados (Modo Oscuro Puro)
st.set_page_config(page_title="Soccer Buddy LITE Pro", layout="wide", page_icon="⚽")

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
        div[data-testid="stMetricBlock"] {
            background-color: #07261d;
            border: 1px solid #0d4234;
            border-radius: 8px;
            padding: 10px;
        }
    </style>
""", unsafe_allow_html=True)

# --- PARÁMETROS FISIOLÓGICOS DEL ATLETA ---
DB_FILE = "historial_lite_analytics.xlsx"
FC_MAX_HISTORICA = 195  # Frecuencia Cardíaca Máxima real
FC_REPOSO = 58          # Frecuencia Cardíaca en reposo

COLUMNAS_DB = [
    "Fecha", "Categoría", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Ritmo Medio (min/km)", "Velocidad Máx (km/h)", "Sprints",
    "FC Promedio (bpm)", "FC Máxima (bpm)", "Calorías Activas (kcal)",
    "Carga sRPE", "Carga TRIMP", "Carga Mecánica",
    "Eficiencia CV", "Densidad Sprints (sp/min)", "Distancia HSR Est (m)"
]

# --- FUNCIONES DE PERSISTENCIA EN GITHUB ---
def obtener_config_github():
    if "github" in st.secrets:
        token = st.secrets["github"].get("token", "").strip()
        repo = st.secrets["github"].get("repo", "").strip()
        branch = st.secrets["github"].get("branch", "main").strip()
        if token and repo:
            return token, repo, branch
    return None, None, None

def cargar_datos():
    token, repo, branch = obtener_config_github()
    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}?ref={branch}"
        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json"
        }
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code == 200:
                contenido_b64 = resp.json()["content"]
                bytes_excel = base64.b64decode(contenido_b64)
                df = pd.read_excel(io.BytesIO(bytes_excel), engine="openpyxl")
                for col in COLUMNAS_DB:
                    if col not in df.columns:
                        df[col] = 0.0
                df["Fecha"] = pd.to_datetime(df["Fecha"])
                return df[COLUMNAS_DB], "☁️ Sincronizado con GitHub"
            elif resp.status_code == 404:
                return pd.DataFrame(columns=COLUMNAS_DB), "☁️ Listo para crear Excel en GitHub"
            else:
                st.sidebar.warning(f"Aviso GitHub ({resp.status_code}): revisa tu token/repo.")
        except Exception as e:
            st.sidebar.warning(f"No se pudo conectar a GitHub: {e}")

    # Respaldo local si no hay conexión o secrets aún
    if os.path.exists(DB_FILE):
        df = pd.read_excel(DB_FILE, engine="openpyxl")
        for col in COLUMNAS_DB:
            if col not in df.columns:
                df[col] = 0.0
        df["Fecha"] = pd.to_datetime(df["Fecha"])
        return df[COLUMNAS_DB], "💾 Modo Local (Configura GitHub Secrets)"
    
    return pd.DataFrame(columns=COLUMNAS_DB), "🆕 Historial Vacío"

def guardar_datos(df):
    # Guardar respaldo local siempre
    df.to_excel(DB_FILE, index=False, engine="openpyxl")
    
    token, repo, branch = obtener_config_github()
    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json"
        }
        try:
            # Consultar SHA actual si el archivo ya existe en el repositorio
            sha = None
            get_resp = requests.get(f"{url}?ref={branch}", headers=headers, timeout=10)
            if get_resp.status_code == 200:
                sha = get_resp.json().get("sha")
            
            # Convertir DataFrame a bytes de Excel en memoria
            buffer = io.BytesIO()
            df.to_excel(buffer, index=False, engine="openpyxl")
            contenido_b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
            
            payload = {
                "message": f"Actualización historial Soccer Buddy ({datetime.now().strftime('%Y-%m-%d %H:%M')})",
                "content": contenido_b64,
                "branch": branch
            }
            if sha:
                payload["sha"] = sha
                
            put_resp = requests.put(url, headers=headers, json=payload, timeout=15)
            if put_resp.status_code in [200, 201]:
                return True, "☁️ Guardado en GitHub exitosamente"
            else:
                return False, f"Error al subir a GitHub ({put_resp.status_code}): {put_resp.text}"
        except Exception as e:
            return False, f"Error de red con GitHub: {e}"
    return True, "💾 Guardado localmente (sin credenciales GitHub)"

# --- MOTOR DE CÁLCULO MULTIDEPORTE (ESTILO GPS STATSPORTS) ---
def calcular_metricas_sesion(categoria, duracion, esfuerzo, distancia, ritmo, vel_max, sprints, fc_prom, fc_max, calorias):
    # 1. Carga Interna Subjetiva (sRPE) - Universal
    carga_srpe = round(duracion * esfuerzo, 1)
    
    # 2. Carga Interna Cardiovascular (TRIMP de Banister por Reserva Cardíaca) - Universal
    hrr = max(0.0, min(1.2, (fc_prom - FC_REPOSO) / (FC_MAX_HISTORICA - FC_REPOSO)))
    factor_exp = 0.64 * np.exp(1.92 * hrr)
    carga_trimp = round(duracion * hrr * factor_exp, 1)
    
    # 3. Métricas Específicas y Carga Mecánica/Neuromuscular por Categoría
    if categoria in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
        ritmo_calc = round(duracion / distancia, 2) if distancia > 0 else 0.0
        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        # Estimación de metros a alta intensidad (HSR > 19.8 km/h)
        distancia_hsr = round((distancia * 1000 * 0.08) + (sprints * 18.0), 1)
        # Fútbol 5 tiene mayor densidad de frenadas y giros por minuto
        factor_formato = 1.15 if categoria == "Partido futbol 5" else (1.05 if categoria == "Partido futbol 11" else 1.0)
        carga_mecanica = round(((distancia * 95) + (sprints * 14) + (distancia_hsr * 0.15)) * factor_formato, 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        
    elif categoria == "Salida a correr":
        ritmo_calc = round(ritmo, 2)
        vel_max = round(60.0 / ritmo, 1) if ritmo > 0 else 0.0
        sprints = 0
        densidad_sprints = 0.0
        # Si el ritmo promedio es rápido (< 4:45 min/km), se estima fracción en zona de alta velocidad
        factor_ritmo = max(0.0, (5.5 - ritmo) / 2.5) if 0 < ritmo < 5.5 else 0.0
        distancia_hsr = round((distancia * 1000) * min(0.6, factor_ritmo), 1)
        carga_mecanica = round((distancia * 105) + (distancia_hsr * 0.12), 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        
    else:  # Entrenamiento de fuerza
        distancia = 0.0
        ritmo_calc = 0.0
        vel_max = 0.0
        sprints = 0
        densidad_sprints = 0.0
        distancia_hsr = 0.0
        # Equivalente de fatiga neuromuscular por trabajo de fuerza y densidad calórica
        carga_mecanica = round((carga_srpe * 0.85) + (calorias * 0.15), 1)
        eficiencia_cv = round(calorias / fc_prom, 2) if fc_prom > 0 else 0.0

    return {
        "Distancia (km)": round(distancia, 2),
        "Ritmo Medio (min/km)": ritmo_calc,
        "Velocidad Máx (km/h)": round(vel_max, 1),
        "Sprints": int(sprints),
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr
    }

# Cargar datos iniciales
df_historial, estado_sync = cargar_datos()

# --- BARRA LATERAL IZQUIERDA ---
with st.sidebar:
    logo_path = "logo_lite.png"
    if os.path.exists(logo_path):
        st.image(logo_path, use_container_width=True)
    else:
        st.markdown("## ⚽ Soccer Buddy LITE")
    
    st.caption(f"Estado: {estado_sync}")
    st.divider()
    st.markdown("### 📝 Registrar Nueva Sesión")
    
    # Selector fuera del formulario para actualizar campos dinámicamente
    categorias = [
        "Entrenamiento de Futbol",
        "Partido futbol 11",
        "Partido futbol 5",
        "Salida a correr",
        "Entrenamiento de fuerza"
    ]
    categoria = st.selectbox("Categoría de Sesión", categorias)
    
    with st.form("form_registro", clear_on_submit=True):
        fecha = st.date_input("Fecha de la Sesión", datetime.today())
        duracion = st.number_input("Duración Total (minutos)", min_value=1, max_value=300, value=60)
        esfuerzo = st.slider("Esfuerzo Percibido (RPE 1-10)", 1, 10, 7)
        
        distancia = 0.0
        ritmo = 0.0
        vel_max = 0.0
        sprints = 0
        
        if categoria in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
            st.markdown("**Datos Pitch Pulse (Apple Watch):**")
            distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=25.0, value=6.2, step=0.1)
            vel_max = st.number_input("Velocidad Máxima (km/h)", min_value=0.0, max_value=45.0, value=25.0, step=0.1)
            sprints = st.number_input("Sprints Realizados", min_value=0, max_value=120, value=14)
            
        elif categoria == "Salida a correr":
            st.markdown("**Datos App Entreno (Carrera):**")
            distancia = st.number_input("Distancia Recorrida (km)", min_value=0.1, max_value=45.0, value=5.0, step=0.1)
            ritmo = st.number_input("Ritmo Medio (min/km, ej: 5.15)", min_value=2.0, max_value=15.0, value=5.10, step=0.05)
            
        else:
            st.info("💪 Fuerza: Se registrará carga cardiovascular y fatiga neuromuscular.")
            
        st.markdown("**Datos Cardiovasculares (Apple Watch):**")
        fc_prom = st.number_input("FC Promedio (bpm)", min_value=40, max_value=220, value=148)
        fc_max = st.number_input("FC Máxima (bpm)", min_value=40, max_value=220, value=178)
        calorias = st.number_input("Calorías Activas (kcal)", min_value=0, max_value=2500, value=520)
        
        submit = st.form_submit_button("💾 Guardar Sesión")
        
        if submit:
            metricas = calcular_metricas_sesion(
                categoria, duracion, esfuerzo, distancia, ritmo, vel_max, sprints, fc_prom, fc_max, calorias
            )
            
            nueva_fila = {
                "Fecha": pd.to_datetime(fecha),
                "Categoría": categoria,
                "Duración (min)": duracion,
                "Esfuerzo (1-10)": esfuerzo,
                "FC Promedio (bpm)": fc_prom,
                "FC Máxima (bpm)": fc_max,
                "Calorías Activas (kcal)": calorias,
                **metricas
            }
            
            df_historial = pd.concat([df_historial, pd.DataFrame([nueva_fila])], ignore_index=True)
            df_historial = df_historial.sort_values(by="Fecha").reset_index(drop=True)
            ok, msg = guardar_datos(df_historial)
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)

# --- CUERPO PRINCIPAL (DASHBOARD) ---
st.title("⚽ Soccer Buddy - LITE Pro Multideporte")
st.subheader("Control Integrado de Carga (Fútbol + Carrera + Fuerza) y Prevención de Lesiones")

if not df_historial.empty:
    df_historial = df_historial.sort_values(by="Fecha").reset_index(drop=True)
    hoy = pd.to_datetime(datetime.today().date())
    fecha_ref = max(df_historial["Fecha"].max(), hoy)
    
    # Agrupación diaria para manejar días con doble sesión (ej. Fuerza + Fútbol)
    rango_28d = pd.date_range(end=fecha_ref, periods=28, freq="D")
    df_diario = (
        df_historial.groupby("Fecha")[["Carga TRIMP", "Carga sRPE", "Carga Mecánica", "Distancia (km)", "Distancia HSR Est (m)"]]
        .sum()
        .reindex(rango_28d, fill_value=0.0)
    )
    
    # Cálculos de Prevención de Lesiones (Últimos 7 días vs Promedio Semanal 28 días)
    carga_aguda_trimp = df_diario.iloc[-7:]["Carga TRIMP"].sum()
    carga_cronica_trimp = df_diario["Carga TRIMP"].sum() / 4.0
    acwr_global = round(carga_aguda_trimp / carga_cronica_trimp, 2) if carga_cronica_trimp > 0 else 0.0
    
    carga_aguda_mec = df_diario.iloc[-7:]["Carga Mecánica"].sum()
    carga_cronica_mec = df_diario["Carga Mecánica"].sum() / 4.0
    acwr_mecanico = round(carga_aguda_mec / carga_cronica_mec, 2) if carga_cronica_mec > 0 else 0.0
    
    # Índice de Monotonía y Tensión (Foster) de los últimos 7 días
    cargas_7d = df_diario.iloc[-7:]["Carga sRPE"]
    media_7d = cargas_7d.mean()
    std_7d = cargas_7d.std(ddof=0)
    monotonia = round(media_7d / std_7d, 2) if std_7d > 0 else 0.0
    tension_strain = round(cargas_7d.sum() * monotonia, 0)
    
    # --- SEMÁFORO DE RIESGO DE LESIÓN ---
    st.write("### 🛡️ Semáforo de Riesgo de Lesión y Fatiga Acumulada")
    
    if acwr_global < 0.8:
        estado_semaforo = "🔵 BAJO (Sub-entrenamiento / Recuperación)"
        color_banner = "#2980b9"
        detalle_semaforo = "Carga semanal inferior a tu promedio mensual. Ideal tras semanas exigentes, pero vigila no perder ritmo competitivo."
    elif 0.8 <= acwr_global <= 1.3:
        estado_semaforo = "🟢 ÓPTIMO (Zona Dulce de Rendimiento)"
        color_banner = "#27ae60"
        detalle_semaforo = "Equilibrio ideal entre fútbol, carrera y fuerza. Estás construyendo adaptación con mínimo riesgo de lesión."
    elif 1.3 < acwr_global <= 1.5:
        estado_semaforo = "🟡 PRECAUCIÓN (Fatiga Aguda Elevada)"
        color_banner = "#d4ac0d"
        detalle_semaforo = "El volumen acumulado de esta semana subió rápido. Modera el impacto en pesas o sprints antes de tu próximo partido."
    else:
        estado_semaforo = "🔴 PELIGRO (Sobreentrenamiento / Alto Riesgo)"
        color_banner = "#c0392b"
        detalle_semaforo = "Pico crítico de carga semanal. Prioriza descanso, movilidad y descarga muscular para evitar lesiones de tejidos blandos."

    st.markdown(f"""
    <div style="background-color:{color_banner}; padding:18px; border-radius:8px; text-align:center; margin-bottom: 12px;">
        <h2 style="color:white !important; margin:0; font-weight: bold;">ACWR Global: {acwr_global} | ACWR Mecánico: {acwr_mecanico}</h2>
        <h4 style="color:white !important; margin:6px 0 0 0;">{estado_semaforo}</h4>
    </div>
    """, unsafe_allow_html=True)
    st.caption(f"ℹ️ *{detalle_semaforo}*")
    
    # Tarjetas de resumen semanal (7 días)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Carga Semanal (sRPE)", f"{int(cargas_7d.sum())} AU", help="Suma de Duración x RPE en los últimos 7 días.")
    c2.metric("Carga Mecánica (7d)", f"{int(carga_aguda_mec)} pts", help="Impacto neuromuscular combinado de fútbol, carrera y pesas.")
    c3.metric("Monotonía Semanal", f"{monotonia}", delta="Ideal < 2.0", delta_color="off")
    c4.metric("Tensión (Strain)", f"{int(tension_strain)}", help="Índice de estrés acumulado (Carga Semanal x Monotonía).")
    
    st.divider()
    
    # --- MÉTRICAS DE LA ÚLTIMA SESIÓN ---
    ultima = df_historial.iloc[-1]
    st.write(f"### 📊 Última Sesión Registrada: {ultima['Categoría']} ({ultima['Fecha'].strftime('%d/%m/%Y')})")
    
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Carga TRIMP", f"{ultima['Carga TRIMP']}")
    m2.metric("Carga Mecánica", f"{ultima['Carga Mecánica']}")
    m3.metric("Distancia", f"{ultima['Distancia (km)']} km")
    m4.metric("HSR Estimado", f"{int(ultima['Distancia HSR Est (m)'])} m")
    m5.metric("Eficiencia CV", f"{ultima['Eficiencia CV']}")
    
    st.divider()
    
    # --- GRÁFICOS TIPO GPS PROFESIONAL ---
    st.write("### 📈 Evolución de Carga Diaria y Distribución por Categoría")
    col_g1, col_g2 = st.columns([2, 1])
    
    with col_g1:
        st.markdown("**Carga Cardiovascular (TRIMP) vs Carga Mecánica (Últimos 28 días)**")
        df_grafico = df_diario[["Carga TRIMP", "Carga Mecánica"]].copy()
        df_grafico.index = df_grafico.index.strftime("%d/%m")
        st.bar_chart(df_grafico)
        
    with col_g2:
        st.markdown("**Aporte de Carga sRPE por Disciplina**")
        df_cat = df_historial.groupby("Categoría")["Carga sRPE"].sum()
        st.bar_chart(df_cat)
        
    st.divider()
    
    # --- HISTORIAL Y GESTIÓN DE REGISTROS ---
    with st.expander("📋 Ver Historial Completo / Eliminar Registros", expanded=False):
        df_mostrar = df_historial.copy()
        df_mostrar["Fecha"] = df_mostrar["Fecha"].dt.strftime("%Y-%m-%d")
        st.dataframe(df_mostrar.iloc[::-1], use_container_width=True)
        
        st.markdown("#### 🗑️ Eliminar un registro específico")
        opciones_borrar = [
            f"{idx} | {row['Fecha'].strftime('%Y-%m-%d')} - {row['Categoría']} ({row['Duración (min)']} min)"
            for idx, row in df_historial.iterrows()
        ]
        seleccion_borrar = st.selectbox("Selecciona la sesión a eliminar:", opciones_borrar[::-1])
        if st.button("Eliminar Registro Seleccionado"):
            idx_borrar = int(seleccion_borrar.split(" | ")[0])
            df_historial = df_historial.drop(index=idx_borrar).reset_index(drop=True)
            ok, msg = guardar_datos(df_historial)
            if ok:
                st.success("Registro eliminado y sincronizado.")
                st.rerun()
            else:
                st.error(msg)
else:
    st.info("👋 Bienvenido a Soccer Buddy LITE Pro. Registra tu primera sesión en la barra lateral izquierda (Fútbol, Carrera o Fuerza) para activar el monitoreo de fatiga y riesgo de lesión.")
