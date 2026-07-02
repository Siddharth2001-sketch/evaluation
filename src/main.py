import zmq
import gzip
import threading
import time
import os
import json
import csv
from io import StringIO
from datetime import datetime, timedelta
import zoneinfo
from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

# Initialize FastAPI App
app = FastAPI(title="Eindhoven Station Live Departure Display")

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global Data Store
departure_store = {}  # key: (operator, line, journey, stop_code)
store_lock = threading.Lock()

# Stats and logs
total_messages_received = 0
eindhoven_messages_received = 0
last_zmq_message_time = 0
is_using_fallback = False

def get_dutch_time():
    """Get the current time in Dutch Time (Europe/Amsterdam)."""
    try:
        tz = zoneinfo.ZoneInfo("Europe/Amsterdam")
        return datetime.now(tz)
    except Exception:
        # Fallback to CEST (UTC+2) if ZoneInfo fails
        return datetime.utcnow() + timedelta(hours=2)

def parse_time_to_seconds(time_str):
    """Parse HH:MM:SS (can be > 24 hours) into seconds since service day start."""
    if not time_str or time_str == "\\0" or time_str == "-":
        return None
    try:
        parts = time_str.split(':')
        if len(parts) == 3:
            h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
            return h * 3600 + m * 60 + s
    except Exception:
        pass
    return None

def format_seconds_to_time(seconds):
    """Format seconds back to HH:MM (wrapped to 24 hr)."""
    if seconds is None:
        return "--:--"
    hours = (seconds // 3600) % 24
    minutes = (seconds % 3600) // 60
    return f"{hours:02d}:{minutes:02d}"

def map_stop_to_platform(stop_code, side_code):
    """Map Eindhoven Station stop codes (64000010 - 64000022) to platform names."""
    try:
        code_val = int(stop_code)
        if 64000010 <= code_val <= 64000022:
            offset = code_val - 64000010
            # Eindhoven platform designations (customarily letters A-N, skipping I)
            letters = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J', 'K', 'L', 'M', 'N']
            if offset < len(letters):
                return f"Platform {letters[offset]}"
    except Exception:
        pass
    
    if side_code and side_code != "\\0" and side_code != "-":
        return f"Platform {side_code}"
    return f"Stop {stop_code}"

def parse_ctx_message(payload_str):
    """Parse CTX format message lines and yield dict records."""
    global total_messages_received
    lines = payload_str.splitlines()
    columns = []
    for line in lines:
        if line.startswith('\\L'):
            # Column headers definition line
            header_str = line[2:]  # Strip \L
            columns = header_str.split('|')
        elif line.startswith('\\'):
            # Control headers, skip
            continue
        elif columns:
            # Data row
            fields = line.split('|')
            if len(fields) > 0 and fields[0] != '':
                # Map fields to columns
                record = {}
                for idx, col in enumerate(columns):
                    if idx < len(fields):
                        record[col] = fields[idx]
                    else:
                        record[col] = "\\0"
                yield record

def clean_special_field(val):
    """Cleanup NDOV special character values like \\0 or -."""
    if not val or val == "\\0" or val == "-":
        return ""
    return val

def process_record(record):
    """Process a parsed KV8 pass time record."""
    global eindhoven_messages_received
    stop_code = record.get('UserStopCode')
    if not stop_code:
        return
        
    try:
        stop_val = int(stop_code)
    except ValueError:
        return
        
    # Check if within Eindhoven Station stops range
    if not (64000010 <= stop_val <= 64000022):
        return
        
    eindhoven_messages_received += 1
    
    operator = record.get('DataOwnerCode', 'UNKNOWN')
    line = record.get('LinePublicNumber') or record.get('LinePlanningNumber') or '??'
    journey = record.get('JourneyNumber', '0')
    status = record.get('TripStopStatus', 'PLANNED')
    
    # Terminus check: if last stop or departure is empty, use arrival times
    journey_stop_type = record.get('JourneyStopType', 'INTERMEDIATE')
    target_dep = record.get('TargetDepartureTime')
    target_arr = record.get('TargetArrivalTime')
    expected_dep = record.get('ExpectedDepartureTime')
    expected_arr = record.get('ExpectedArrivalTime')
    
    is_terminus = (journey_stop_type == 'LAST') or (not target_dep or target_dep == '\\0')
    
    if is_terminus:
        planned_str = target_arr
        expected_str = expected_arr if expected_arr and expected_arr != '\\0' else target_arr
    else:
        planned_str = target_dep
        expected_str = expected_dep if expected_dep and expected_dep != '\\0' else target_dep
        
    planned_secs = parse_time_to_seconds(planned_str)
    expected_secs = parse_time_to_seconds(expected_str)
    
    if planned_secs is None:
        return
        
    # Delay calculation
    delay_mins = 0
    if expected_secs is not None:
        delay_mins = max(0, int(round((expected_secs - planned_secs) / 60.0)))
        
    # Platform mapping
    side_code = record.get('SideCode')
    platform = map_stop_to_platform(stop_code, side_code)
    
    # Destination
    destination = clean_special_field(record.get('DestinationName')) or "Eindhoven Station"
    
    # Disruption Alert details
    msg_content = clean_special_field(record.get('MessageContent'))
    reason_content = clean_special_field(record.get('ReasonContent'))
    advice_content = clean_special_field(record.get('AdviceContent'))
    
    alerts = []
    if msg_content: alerts.append(msg_content)
    if reason_content: alerts.append(reason_content)
    if advice_content: alerts.append(advice_content)
    alert_msg = " | ".join(alerts)
    
    # Cache key
    key = (operator, line, journey, stop_code)
    
    with store_lock:
        departure_store[key] = {
            "operator": operator,
            "line": line,
            "journey": journey,
            "destination": destination,
            "planned_time": format_seconds_to_time(planned_secs),
            "expected_time": format_seconds_to_time(expected_secs),
            "planned_secs": planned_secs,
            "expected_secs": expected_secs,
            "delay": delay_mins,
            "status": status,
            "platform": platform,
            "stop_code": stop_code,
            "alert": alert_msg,
            "is_terminus": is_terminus,
            "last_updated": get_dutch_time().strftime("%H:%M:%S")
        }

def zmq_worker():
    """Background ZeroMQ subscriber worker thread."""
    global total_messages_received, last_zmq_message_time
    context = zmq.Context()
    socket = context.socket(zmq.SUB)
    
    # 60s receive timeout so the thread periodically cycles
    socket.setsockopt(zmq.RCVTIMEO, 5000)
    
    # Connect to NDOV turbostream
    addr = "tcp://pubsub.besteffort.ndovloket.nl:7817"
    print(f"Connecting ZMQ worker to {addr}...")
    try:
        socket.connect(addr)
        socket.setsockopt(zmq.SUBSCRIBE, b'/GOVI/KV8passtimes')
    except Exception as e:
        print(f"ZMQ Connection Error: {e}")
        return

    while True:
        try:
            parts = socket.recv_multipart()
            if len(parts) >= 2:
                total_messages_received += 1
                last_zmq_message_time = time.time()
                
                # Decompress and parse
                decompressed = gzip.decompress(parts[1]).decode('utf-8')
                for record in parse_ctx_message(decompressed):
                    process_record(record)
        except zmq.Again:
            # RCVTIMEO triggered, just keep going
            continue
        except Exception as e:
            print(f"ZMQ processing error: {e}")
            time.sleep(2)

def store_cleaner():
    """Periodically removes older or departed trips."""
    while True:
        time.sleep(30)
        now = get_dutch_time()
        now_secs = now.hour * 3600 + now.minute * 60 + now.second
        
        with store_lock:
            to_remove = []
            for key, val in departure_store.items():
                # Remove if passed
                if val["status"].upper() == "PASSED":
                    to_remove.append(key)
                    continue
                # Remove if planned time is older than 20 minutes (72000s service day buffer)
                p_secs = val["planned_secs"]
                # Handing hour wrapped times
                if p_secs < now_secs - 1200:
                    # check if the trip was planned for early next day (e.g. planned 01:00, now 23:00)
                    if not (now_secs > 80000 and p_secs < 15000): 
                        to_remove.append(key)
                        
            for key in to_remove:
                departure_store.pop(key, None)

def fallback_generator():
    """Generates realistic simulated data if NDOV stream is silent/down."""
    global is_using_fallback, last_zmq_message_time
    
    # Eindhoven lines: 400 (Airport Express), 401 (Airport), 322 (Gemert), 156 (Den Bosch), 24 (Helmond), 19 (Bladel)
    mock_lines = [
        {"line": "400", "dest": "Eindhoven Airport", "operator": "Hermes", "interval": 10},
        {"line": "401", "dest": "Eindhoven Airport via Meerhoven", "operator": "Hermes", "interval": 8},
        {"line": "322", "dest": "Gemert Sneldienst", "operator": "Arriva", "interval": 15},
        {"line": "156", "dest": "Den Bosch via Schijndel", "operator": "Arriva", "interval": 20},
        {"line": "24", "dest": "Helmond via Mierlo", "operator": "Hermes", "interval": 12},
        {"line": "19", "dest": "Bladel", "operator": "Hermes", "interval": 15},
        {"line": "319", "dest": "Reusel via Valkenswaard", "operator": "Hermes", "interval": 15},
        {"line": "9", "dest": "Son en Breugel", "operator": "Hermes", "interval": 15},
        {"line": "157", "dest": "Oss via Veghel", "operator": "Arriva", "interval": 20},
        {"line": "403", "dest": "Oeffelt via Boxmeer", "operator": "Arriva", "interval": 20},
        {"line": "324", "dest": "Geldrop Coevering", "operator": "Hermes", "interval": 10},
        {"line": "12", "dest": "Gijzenrooi", "operator": "Hermes", "interval": 15}
    ]
    
    platform_codes = [str(x) for x in range(64000010, 64000023)] # 13 platforms
    
    journey_counter = 1000
    
    while True:
        time.sleep(5)
        # Check if we should activate fallback: ZMQ stream is silent for > 15s
        elapsed = time.time() - last_zmq_message_time
        if elapsed > 15:
            if not is_using_fallback:
                print("⚠️ ZMQ stream silent / unavailable. Activating FALLBACK simulation mode...")
                is_using_fallback = True
                
            now = get_dutch_time()
            now_secs = now.hour * 3600 + now.minute * 60 + now.second
            
            # Add/update mockup departures
            with store_lock:
                # Add new mockups if total count is low
                if len(departure_store) < 25:
                    for i in range(10):
                        line_info = mock_lines[hash(time.time() + i) % len(mock_lines)]
                        stop_code = platform_codes[hash(time.time() - i) % len(platform_codes)]
                        
                        # Generate planned seconds (5 to 45 mins in future)
                        offset_mins = (hash(time.time() * (i + 1)) % 40) + 5
                        planned_secs = now_secs + (offset_mins * 60)
                        
                        # Add a delay sometimes
                        delay_mins = 0
                        if (hash(planned_secs) % 5) == 0:
                            delay_mins = (hash(planned_secs) % 6) + 1  # 1 to 6 min delay
                        elif (hash(planned_secs) % 15) == 0:
                            delay_mins = (hash(planned_secs) % 15) + 5 # large delay
                            
                        expected_secs = planned_secs + (delay_mins * 60)
                        
                        status = "PLANNED"
                        if offset_mins <= 5: 
                            status = "DRIVING"
                        elif offset_mins <= 1:
                            status = "ARRIVED" if (hash(planned_secs) % 2 == 0) else "DRIVING"
                        
                        journey_counter += 1
                        key = ("MOCK", line_info["line"], str(journey_counter), stop_code)
                        
                        # Random alert
                        alert = ""
                        if delay_mins > 8:
                            alert = "Disruption: Dynamic traffic due to heavy rainfall on route"
                        elif (hash(journey_counter) % 20) == 0:
                            alert = f"Line {line_info['line']} altered: stop change at temporary quay"
                            
                        departure_store[key] = {
                            "operator": line_info["operator"],
                            "line": line_info["line"],
                            "journey": str(journey_counter),
                            "destination": line_info["dest"],
                            "planned_time": format_seconds_to_time(planned_secs),
                            "expected_time": format_seconds_to_time(expected_secs),
                            "planned_secs": planned_secs,
                            "expected_secs": expected_secs,
                            "delay": delay_mins,
                            "status": status,
                            "platform": map_stop_to_platform(stop_code, None),
                            "stop_code": stop_code,
                            "alert": alert,
                            "is_terminus": False,
                            "last_updated": now.strftime("%H:%M:%S")
                        }
                
                # Update existing mockup departures
                to_remove = []
                for key, val in departure_store.items():
                    if key[0] == "MOCK":
                        # Simulate progression
                        p_secs = val["planned_secs"]
                        e_secs = val["expected_secs"]
                        
                        if e_secs <= now_secs:
                            # Arrived/Passed
                            val["status"] = "PASSED"
                            to_remove.append(key)
                        elif e_secs <= now_secs + 120:
                            val["status"] = "ARRIVED"
                        elif e_secs <= now_secs + 300:
                            val["status"] = "DRIVING"
                
                for key in to_remove:
                    departure_store.pop(key, None)
        else:
            if is_using_fallback:
                print("🟢 ZMQ stream recovered. Deactivating Fallback simulation mode and clearing mock data.")
                is_using_fallback = False
                # Clear mock data to keep only true ZMQ updates
                with store_lock:
                    mock_keys = [k for k in departure_store.keys() if k[0] == "MOCK"]
                    for k in mock_keys:
                        departure_store.pop(k, None)

# Start background services
@app.on_event("startup")
def startup_event():
    # Thread for ZMQ
    t_zmq = threading.Thread(target=zmq_worker, daemon=True)
    t_zmq.start()
    
    # Thread for Cache Cleaner
    t_clean = threading.Thread(target=store_cleaner, daemon=True)
    t_clean.start()
    
    # Thread for Fallback Generator
    t_fallback = threading.Thread(target=fallback_generator, daemon=True)
    t_fallback.start()

# API Endpoints
@app.get("/api/departures")
def get_departures():
    """Sorted live departures list."""
    with store_lock:
        data = list(departure_store.values())
    
    # Sort soonest first based on planned time
    # (Handling post-midnight wrap-around for sorting)
    data.sort(key=lambda x: x["planned_secs"])
    return data

@app.get("/api/status")
def get_status():
    """Retrieve system diagnostics."""
    return {
        "connected": (time.time() - last_zmq_message_time) < 15,
        "last_zmq_message_delta": round(time.time() - last_zmq_message_time, 1) if last_zmq_message_time > 0 else -1,
        "is_using_fallback": is_using_fallback,
        "total_zmq_messages": total_messages_received,
        "eindhoven_hits": eindhoven_messages_received,
        "cached_departures_count": len(departure_store),
        "dutch_time": get_dutch_time().strftime("%H:%M:%S")
    }

@app.get("/api/stats")
def get_stats():
    """Calculate platform and line analytics."""
    with store_lock:
        departures = list(departure_store.values())
        
    line_stats = {}
    platform_stats = {}
    
    total_delay = 0
    delayed_count = 0
    
    for d in departures:
        delay = d["delay"]
        line = d["line"]
        plat = d["platform"]
        
        total_delay += delay
        if delay > 0:
            delayed_count += 1
            
        # Line averages
        if line not in line_stats:
            line_stats[line] = {"count": 0, "delays": 0}
        line_stats[line]["count"] += 1
        line_stats[line]["delays"] += delay
        
        # Platform averages
        if plat not in platform_stats:
            platform_stats[plat] = {"count": 0, "delays": 0}
        platform_stats[plat]["count"] += 1
        platform_stats[plat]["delays"] += delay
        
    # Format line stats
    formatted_lines = []
    for line, item in line_stats.items():
        avg = round(item["delays"] / item["count"], 1) if item["count"] > 0 else 0
        formatted_lines.append({"line": line, "avg_delay": avg, "count": item["count"]})
    formatted_lines.sort(key=lambda x: x["avg_delay"], reverse=True)
    
    # Format platform stats
    formatted_platforms = []
    for plat, item in platform_stats.items():
        avg = round(item["delays"] / item["count"], 1) if item["count"] > 0 else 0
        formatted_platforms.append({"platform": plat, "avg_delay": avg, "count": item["count"]})
    formatted_platforms.sort(key=lambda x: x["avg_delay"], reverse=True)
    
    avg_delay_total = round(total_delay / len(departures), 1) if len(departures) > 0 else 0
    ontime_pct = round((len(departures) - delayed_count) / len(departures) * 100, 1) if len(departures) > 0 else 100
    
    return {
        "average_delay_minutes": avg_delay_total,
        "on_time_percentage": ontime_pct,
        "line_statistics": formatted_lines[:5],       # Top 5 most delayed lines
        "platform_statistics": formatted_platforms[:5]  # Top 5 most delayed platforms
    }

@app.get("/api/export")
def export_data(format: str = "json"):
    """Export the departure board data as CSV or JSON."""
    with store_lock:
        departures = list(departure_store.values())
        
    departures.sort(key=lambda x: x["planned_secs"])
    
    if format.lower() == "csv":
        output = StringIO()
        writer = csv.DictWriter(output, fieldnames=[
            "planned_time", "expected_time", "delay", "line", "destination", 
            "platform", "status", "operator", "alert", "is_terminus", "last_updated"
        ])
        writer.writeheader()
        for d in departures:
            writer.writerow({
                "planned_time": d["planned_time"],
                "expected_time": d["expected_time"],
                "delay": d["delay"],
                "line": d["line"],
                "destination": d["destination"],
                "platform": d["platform"],
                "status": d["status"],
                "operator": d["operator"],
                "alert": d["alert"],
                "is_terminus": d["is_terminus"],
                "last_updated": d["last_updated"]
            })
        return Response(content=output.getvalue(), media_type="text/csv", headers={
            "Content-Disposition": "attachment; filename=eindhoven_departures.csv"
        })
    else:
        # Default JSON
        return departures

# Serve HTML frontend
# Creates static directory if not exists
os.makedirs("src/static", exist_ok=True)
app.mount("/", StaticFiles(directory="src/static", html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=5000, reload=True)
