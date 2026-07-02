# SETUP - Eindhoven Station Live Departure Display

Follow these instructions to run the application on your local machine.

## Prerequisites

Make sure you have **Python 3.9+** and `pip` installed.

## Installation

1. Navigate to the root directory (where `requirements.txt` is located).
2. Install the required dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Running the Application

1. From the project root, start the application:
   ```bash
   python src/main.py
   ```
2. The server will start on port `5000`:
   ```text
   INFO:     Started server process [12345]
   INFO:     Waiting for application startup.
   Connecting ZMQ worker to tcp://pubsub.besteffort.ndovloket.nl:7817...
   INFO:     Application startup complete.
   INFO:     Uvicorn running on http://0.0.0.0:5000 (Press CTRL+C to quit)
   ```

3. Open your web browser and navigate to:
   ```text
   http://localhost:5000
   ```

---

## Features Built

1. **ZeroMQ Data Client**: Connects to `tcp://pubsub.besteffort.ndovloket.nl:7817`, subscribes to the `/GOVI/KV8passtimes` envelopes, decompresses (gzip), and parses CTX records.
2. **Filters & Station Rules**: Automatically filters stop codes `64000010` through `64000022` (Platforms A to N at Eindhoven Station).
3. **Terminus Handling**: Automatically uses `TargetArrivalTime` and `ExpectedArrivalTime` when a trip ends at Eindhoven (no departure time is defined or `LAST` stop type is flagged).
4. **Live Board UI**: Premium dark mode design displaying Line, Destination, Planned/Expected Arrival, Delay (color-coded), Status.
5. **Simulated Fallback**: If the NDOV ZeroMQ stream goes silent or is unavailable (due to network port blocks/firewalls), the system automatically goes into **Fallback Mode** and injects simulated live updates. A status indicator badge shows whether the app is on live stream, fallback mode, or offline.
6. **Polishes & Extras**:
   *   **Search**: Match line numbers or destinations dynamically.
   *   **Statistics**: Computes average delays and on-time percentages.
   *   **Export**: Enables users to download the current departure board in JSON or CSV.
   *   **Diagnostics**: Tracks total messages and specific station hits.

## Tools Used

This project was built and validated using the **Antigravity AI Pair Programmer** by Google DeepMind.
