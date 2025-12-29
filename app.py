import streamlit as st
import serial
import serial.tools.list_ports
import time
import random
import plotly.graph_objects as go
import threading
import math

# Page Config
st.set_page_config(
    page_title="Arduino Temp Monitor",
    page_icon="🌡️",
    layout="wide"
)

# Initialize Session State
if 'reading' not in st.session_state:
    st.session_state.reading = False
if 'serial_connection' not in st.session_state:
    st.session_state.serial_connection = None
if 'current_value' not in st.session_state:
    st.session_state.current_value = 500  # Default raw value mid-range

# --- Helper Functions ---

def get_serial_ports():
    """Lists available serial ports."""
    return [port.device for port in serial.tools.list_ports.comports()]

def raw_to_celsius(raw_value):
    """
    Converts raw analog value (0-1023) to Celsius using Steinhart-Hart equation.
    Assumes: 10k NTC Thermistor, 10k Series Resistor, Beta = 3950.
    """
    if raw_value == 0:
        return -273.15 # Avoid divide by zero, absolute zero
    
    # Constants
    BETA = 3950
    R0 = 10000
    R_SERIES = 10000
    T0 = 298.15 # 25 degrees Celsius in Kelvin
    
    try:
        # Calculate resistance of thermistor
        # ADC = 1023 * R_SERIES / (R_THERM + R_SERIES) -> circuit dependent
        # Common voltage divider: Vout = Vin * R_series / (R_therm + R_series) if measuring across R_series?
        # Let's assume standard: Vout = Vin * R_series / (R_therm + R_series)
        # raw/1023 = 10000 / (R_therm + 10000)
        # (R_therm + 10000) = 10000 * 1023 / raw
        # R_therm = (10000 * 1023 / raw) - 10000
        
        # Alternative: Vout = Vin * R_therm / (R_therm + R_series)
        # raw/1023 = R_therm / (R_therm + 10000)
        # raw * (R_therm + 10000) = 1023 * R_therm
        # raw * 10000 = R_therm * (1023 - raw)
        # R_therm = 10000 * raw / (1023 - raw)
        
        # Let's use the first one (High-side thermistor is safer/common if measuring pull-down resistor voltage)
        # If the NTC is connected to ground and resistor to VCC: Vout is measured between them.
        # Vout = Vin * R_NTC / (R_NTC + R_fixed)
        
        # Let's stick to the log formula directly assuming standard simple Beta calculation
        # R = R_fixed * (1023.0 / raw_value - 1.0)
        
        resistance = R_SERIES * (1023.0 / raw_value - 1.0)
        
        if resistance <= 0:
            return 999 # Error value
            
        steinhart = math.log(resistance / R0) / BETA
        steinhart += 1.0 / T0
        steinhart = 1.0 / steinhart
        temp_c = steinhart - 273.15
        
        return temp_c
    except Exception:
        return 0.0

def read_serial_data(port, baudrate, simulate=False):
    """
    Generator that yields data from serial or simulation.
    This runs in the main loop of the app when 'Start' is pressed.
    """
    if simulate:
        while st.session_state.reading:
            # Simulate a raw value (random walk)
            val = st.session_state.current_value
            delta = random.randint(-15, 15)
            # Constrain to plausible raw range for NTC (e.g., 200-800)
            new_val = max(100, min(900, val + delta)) 
            
            # Occasionally jump
            if random.random() < 0.05:
                # Randomize a jump
                new_val = random.choice([350, 500, 650])
            
            yield new_val
            time.sleep(0.1) 
            
    else:
        ser = None
        try:
            ser = serial.Serial(port, baudrate, timeout=1)
            st.session_state.serial_connection = ser
            time.sleep(2) # Wait for connection to settle
            
            while st.session_state.reading:
                if ser.in_waiting > 0:
                    try:
                        line = ser.readline().decode('utf-8').strip()
                        if line:
                            # Attempt to parse integer
                            val = int(float(line)) # Handle '123' or '123.0'
                            yield val
                    except ValueError:
                        pass # Ignore parse errors
                time.sleep(0.01)
                
        except (serial.SerialException, ValueError) as e:
            st.error(f"Serial Connection Error: {e}")
            st.session_state.reading = False
        finally:
            if ser and ser.is_open:
                ser.close()

def get_gauge_color_celsius(celsius):
    """Returns color based on Celsius ranges."""
    # Assuming:
    # < 20C : Cold (Blue)
    # 20C - 30C : Normal (Green)
    # > 30C : Hot (Red)
    if celsius < 20:
        return "blue"
    elif celsius <= 30:
        return "green"
    else:
        return "red"

# --- UI Layout ---

st.title("🌡️ Arduino Temperature Monitor")

# Sidebar for Configuration
st.sidebar.header("Configuration")

use_simulation = st.sidebar.checkbox("Enable Simulation Mode", value=True)

if not use_simulation:
    available_ports = get_serial_ports()
    selected_port = st.sidebar.selectbox("Select Serial Port", available_ports)
    baud_rate = st.sidebar.selectbox("Baud Rate", [9600, 115200, 57600], index=0)
    
    if st.sidebar.button("Refresh Ports"):
        st.rerun()

# Control Buttons
col1, col2 = st.sidebar.columns(2)
start_btn = col1.button("Start Monitoring", type="primary", disabled=st.session_state.reading)
stop_btn = col2.button("Stop", type="secondary", disabled=not st.session_state.reading)

if start_btn:
    st.session_state.reading = True
    st.rerun()

if stop_btn:
    st.session_state.reading = False
    st.rerun()

# Main Display Area
placeholder = st.empty()

# Monitoring Loop
if st.session_state.reading:
    port = selected_port if not use_simulation else None
    rate = baud_rate if not use_simulation else 9600
    
    # Validation for Real Mode
    if not use_simulation and not port:
         st.error("No serial port selected. Please select a port or enable simulation.")
         st.session_state.reading = False
    else:
        # We use a placeholder to update the chart in place
        try:
            data_generator = read_serial_data(port, rate, simulate=use_simulation)
            
            # Check if we should stop (need to check session state inside loop incase interupted differently, 
            # though Streamlit usually reruns script on interaction)
            
            # Counter for unique keys
            start_time = time.time()
            frame_count = 0
            
            for raw_val in data_generator:
                frame_count += 1
                st.session_state.current_value = raw_val
                
                # Convert to Celsius
                temp_c = raw_to_celsius(raw_val)
                
                # Determine Color
                color = get_gauge_color_celsius(temp_c)
                
                # Create Gauge Chart
                fig = go.Figure(go.Indicator(
                    mode = "gauge+number",
                    value = temp_c,
                    title = {'text': "Temperature (°C)"},
                    gauge = {
                        'axis': {'range': [0, 50], 'tickwidth': 1, 'tickcolor': "darkblue"},
                        'bar': {'color': color},
                        'bgcolor': "white",
                        'borderwidth': 2,
                        'bordercolor': "gray",
                        'steps': [
                            {'range': [0, 20], 'color': 'rgba(0, 0, 255, 0.1)'},
                            {'range': [20, 30], 'color': 'rgba(0, 255, 0, 0.1)'},
                            {'range': [30, 50], 'color': 'rgba(255, 0, 0, 0.1)'}
                        ],
                        'threshold': {
                            'line': {'color': "black", 'width': 4},
                            'thickness': 0.75,
                            'value': temp_c
                        }
                    }
                ))
                
                fig.update_layout(height=400, margin=dict(l=20,r=20,t=50,b=20))
                
                # Display
                with placeholder.container():
                     # Use unique key to prevent Duplicate ID error during loop
                     # Use width="stretch" instead of use_container_width (deprecated)
                    st.plotly_chart(fig, width="stretch", key=f"gauge_{frame_count}")
                    
                    # Descriptive Status
                    status_md = ""
                    if temp_c < 20:
                        status_md = "#### Status: :blue[COOL]"
                    elif temp_c <= 30:
                        status_md = "#### Status: :green[NORMAL]"
                    else:
                        status_md = "#### Status: :red[WARM]"
                    
                    st.markdown(status_md)
                    
                    # Show Raw Value in small text
                    st.caption(f"Raw Sensor Value: {raw_val}")
                    
            # Just small sleep to prevent UI flooding if generator is too fast
            # (Our generator has sleep already)

        except Exception as e:
            st.error(f"An error occurred: {e}")
            st.session_state.reading = False

else:
    # Static view when not running
    raw_val = st.session_state.current_value
    temp_c = raw_to_celsius(raw_val)
    color = get_gauge_color_celsius(temp_c)
    
    fig = go.Figure(go.Indicator(
        mode = "gauge+number",
        value = temp_c,
        title = {'text': "Temperature (°C)"},
        gauge = {
            'axis': {'range': [0, 50]},
            'bar': {'color': color},
            'steps': [
                {'range': [0, 20], 'color': 'rgba(0, 0, 255, 0.1)'},
                {'range': [20, 30], 'color': 'rgba(0, 255, 0, 0.1)'},
                {'range': [30, 50], 'color': 'rgba(255, 0, 0, 0.1)'}
            ]
        }
    ))
    fig.update_layout(height=400)
    
    with placeholder.container():
        st.info("Click 'Start Monitoring' to begin.")
        st.plotly_chart(fig, use_container_width=True)
