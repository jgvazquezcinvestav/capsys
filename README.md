# Visualizador Multicanal Pro (Capsys)

Herramienta de escritorio desarrollada en Python para la visualización, análisis y procesamiento de señales multicanal (16 canales). Incluye capacidades de filtrado por paso de banda, corrección de línea basal, visualización polar en tiempo real, lupa de canal único (SuperZoom) y modos de escala normalizada y absoluta en milivoltios (mV).

---

## 🚀 Para Revisores: Descarga Rápida del Ejecutable (.exe)

Si eres un revisor y **no deseas instalar Python ni dependencias**, puedes descargar y ejecutar la versión compilada directamente en Windows:

- 📦 **[Descarga Directa: visualizerpro3.exe (v1.0.0)](https://github.com/jgvazquezcinvestav/capsys/releases/download/v1.0.0/visualizerpro3.exe)**
- 🏷️ **[Página de Releases en GitHub](https://github.com/jgvazquezcinvestav/capsys/releases/tag/v1.0.0)**

> [!NOTE]
> Al tratarse de un repositorio privado, debes haber iniciado sesión en tu cuenta de GitHub con permisos de revisor/colaborador asignados.
> Al ejecutar por primera vez en Windows, si aparece la advertencia de *SmartScreen*, selecciona **Más información** > **Ejecutar de todas formas**.

---

## 📋 Requisitos del Sistema (Ejecución desde Código Fuente)

- **Sistema Operativo:** Windows 10 / 11 (recomendado para la interfaz gráfica basada en Tkinter).
- **Python:** 3.10 o superior (compatible con Python 3.14).

### Dependencias Principales
- `pandas`
- `numpy`
- `scipy`
- `tkinter` (incluido por defecto en la distribución oficial de Python para Windows)

---

## 🛠️ Instalación y Uso (Código Fuente)

1. **Clonar el repositorio:**
   ```bash
   git clone https://github.com/jgvazquezcinvestav/capsys.git
   cd capsys
   ```

2. **Crear y activar un entorno virtual:**
   ```bash
   # En Windows PowerShell o CMD:
   python -m venv .venv
   .\.venv\Scripts\activate
   ```

3. **Instalar dependencias:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Iniciar la aplicación:**
   ```bash
   python visualizerpro3.py
   ```

---

## 🌟 Características Principales

- **Visualización Multicanal (16 Canales):** Representación temporal simultánea con paleta de colores diferenciada para cada canal.
- **Gráfico Polar Dinámico:** Representación de dispersión angular y de amplitud en tiempo real de los 16 canales.
- **Control de Reproducción:** Play, Pause, Step forward/backward y deslizador de posición temporal.
- **Corrección de Línea Basal:** Filtrado paso banda digital (Butterworth) para aislamiento de señal y eliminación de deriva.
- **Lupa de Canal Único (SuperZoom):** Ventana dedicada para inspeccionar a alta resolución cualquiera de los canales seleccionados.
- **Ventanas de Zoom:** Zoom normalizado automático y zoom absoluto calibrado a 0.5 mV.
- **Compatibilidad de Formatos:** Soporte para archivos `.txt` y `.csv` con matrices de datos multicanal.

---

## 📦 Compilación a Ejecutable (Opcional)

Si deseas recompilar el ejecutable localmente usando PyInstaller:

```bash
pip install pyinstaller
pyinstaller --onefile --noconsole --name visualizerpro3 visualizerpro3.py
```

El binario generado se ubicará en la carpeta `dist/visualizerpro3.exe`.
