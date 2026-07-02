# Part B: Comprehension Answers

This document contains answers to the comprehension questions regarding the BISON KV7/8 Turbo specifications and real-time public transit feeds.

---

### **1. What data does `KV7turbo_planning` contain? Describe the key fields you would find in a planning message.**

`KV7turbo_planning` contains the base timetable or planned schedule information for public transport trips. Rather than sending individual daily updates (which are large and inefficient), the planning files map out the static timetable structure.

Key tables and fields found in a `KV7turbo_planning` message in BISON CTX format include:
*   **`LINE`**: Represents transport lines.
    *   `DataOwnerCode`: The identifier of the transport operator (e.g., GVB, Connexxion, Arriva).
    *   `LinePlanningNumber`: Primary identifier used internally for scheduling.
    *   `LinePublicNumber`: The line number displayed to passengers (e.g., "401", "322").
    *   `LineName`: Descriptive name of the line.
*   **`DESTINATION`**: Represents destinations of transit lines.
    *   `DestinationCode`: Unique code indicating the final terminus.
    *   `DestinationName`: Display text for the destination.
*   **`TIMINGPOINT`**: Definitions of the timing points (stops) where times are recorded.
    *   `TimingPointCode`: Unique national code identifying the physical stop.
    *   `TimingPointName`: Station or stop name.
*   **`LOCALSERVICEGROUPPASSTIME`**: Planned stop passage times for individual trips.
    *   `JourneyNumber`: The unique number identifying the specific trip on a line.
    *   `UserStopOrderNumber`: Ordering index of the stop within the route.
    *   `TargetArrivalTime` & `TargetDepartureTime`: Planned arrival and departure times (relative to the start of the service day, formatted as `HH:MM:SS`, which may exceed `24:00:00` for late-night service).

---

### **2. What data does `KV7turbo_calendar` contain? What is its purpose?**

`KV7turbo_calendar` contains validity records mapping planned schedules (`LocalServiceLevelCode`) to actual calendar dates.

Its purpose is to handle schedule variations without duplicating the static structure (e.g., weekday schedules vs. Sunday/Holiday timetables, or scaling services during school breaks).
Key tables and fields include:
*   **`LOCALSERVICEGROUP`**: Identifies groups/blocks of service patterns.
*   **`LOCALSERVICEGROUPVALIDITY`**: Contains the calendar mappings.
    *   `DataOwnerCode`: The operator code.
    *   `LocalServiceLevelCode`: Code representing the schedule pattern.
    *   `OperationDate`: The actual calendar date (e.g. `2026-07-02`) on which this schedule is active.

---

### **3. How do planning and calendar work together to produce a complete timetable? Explain the relationship between these two message types.**

To generate a complete timetable for any arbitrary calendar date, a consumer must cross-reference both feeds:
1.  The client query looks up the target date in the **Calendar** (`KV7turbo_calendar`) to select which `LocalServiceLevelCode` values are active on that date.
2.  The client matches these active level codes against the **Planning** (`KV7turbo_planning`) data in the `LOCALSERVICEGROUPPASSTIME` table.
3.  Only journeys linked to the active service level codes for that date are instantiated as scheduled departures.

This normalized structure keeps messages small. Changes to the timetable structure only require updating the planning model, while day-to-day activation updates only require republishing the tiny calendar file.

---

### **4. At what time of day would you expect to receive KV7 messages on the ZeroMQ stream, and why?**

You expect to receive daily updates of KV7 turbo messages **during the early morning hours, typically between 02:00 and 04:00 (local Dutch time)**.
*   **Why**: This aligns with the transition between "Service Days" in public transit planning. A service day contains late-night or early-morning trips (e.g. night buses operating until 03:00) which belong to the previous operating day.
*   **Process**: Batch processing systems on the operators' sides compile daily calendars and any timetable changes during the night, publishing the final KV7 streams to NDOV Loket just before the new service day begins at 04:00.

---

### **5. If the real-time KV8 stream goes down, how could you use KV7 data as a fallback to still show departure information at a stop? Describe your approach.**

When the real-time KV8 publisher is offline, the departure board can degrade gracefully to the planned timetable by doing the following:
1.  **Read Active Calendar**: Identify today's active `LocalServiceLevelCode` from the local `KV7turbo_calendar` cache.
2.  **Generate Scheduled List**: Look up matching journeys in `KV7turbo_planning` for the specific stop codes (e.g., Eindhoven Station platforms `64000010` - `64000022`) for the current day.
3.  **Display Planned Times**: Show the departures sorted by `TargetDepartureTime`.
4.  **Indicators**: Replace live delay indicators with `Planned` or `Scheduled` statuses, hiding any "expected time" calculations. Inform users that the display shows a fallback timetable due to stream disruption.
5.  **Remove past trips**: Filter departures where `TargetDepartureTime` is older than the current local clock time.

---

### **6. What is the CTX format? Where does it come from? Is it a widely-used standard?**

*   **What it is**: CTX (**Creativyst Table Exchange**) is a flat, text-based data exchange format conceptually similar to CSV, but designed to allow multiple relational tables to reside within a single file or message payload.
*   **Where it comes from**: It was originally designed and specified by Creativyst (around 2007) as a lightweight, low-overhead alternative to XML for exchanging relational datasets.
*   **Commonality**: It is **not** a widely-used global industry standard (like JSON, CSV, or XML). However, it is deeply embedded in the Dutch public transport domain. The national open data frameworks (BISON KV7/8 turbo) use it because it enables high compression ratios and facilitates simple line-by-line streaming database imports without needing a complex parser.

---

### **7. Sources & References**

1.  **BISON KV78 Turbo Specification**: *CROW-NDOV BISON KV78 turbo v8.5.1.1 EN* (provided PDF spec).
2.  **NDOV Loket Open Data Portal**: [ndovloket.nl](https://ndovloket.nl)
3.  **Creativyst Table Exchange (CTX) Specification**: Historical schema standards for CTX payloads.
4.  **ZeroMQ.org**: PUB/SUB design pattern guides: [zeromq.org/get-started/](https://zeromq.org/get-started/)
