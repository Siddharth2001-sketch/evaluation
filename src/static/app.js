// App settings
const API_DEPARTURES = '/api/departures';
const API_STATUS = '/api/status';
const API_STATS = '/api/stats';

// State Variables
let departuresList = [];
let searchFilterStr = '';

// DOM Elements
const clockDisplay = document.getElementById('clock');
const connectionStatusDot = document.getElementById('connection-status-dot');
const connectionStatusLbl = document.getElementById('connection-status-lbl');
const statZmqMsgs = document.getElementById('stat-zmq-msgs');
const statEhvHits = document.getElementById('stat-ehv-hits');
const statAvgDelay = document.getElementById('stat-avg-delay');
const statOntimePct = document.getElementById('stat-ontime-pct');
const disruptionBanner = document.getElementById('disruption-banner');
const disruptionText = document.getElementById('disruption-text');
const filterInput = document.getElementById('filter-input');
const btnExportCsv = document.getElementById('btn-export-csv');
const btnExportJson = document.getElementById('btn-export-json');
const platformsContainer = document.getElementById('platforms-container');
const lastUpdatedLbl = document.getElementById('last-updated-lbl');

// Clock Update
function startClock() {
    setInterval(() => {
        const now = new Date();
        const timeStr = now.toLocaleTimeString('nl-NL', { hour12: false });
        clockDisplay.textContent = timeStr;
    }, 1000);
}

// Fetch Board Status (Connection State & Diagnostics)
async function fetchStatus() {
    try {
        const response = await fetch(API_STATUS);
        if (!response.ok) throw new Error('Network error');
        const status = await response.json();
        
        // Update ZMQ stats counters
        statZmqMsgs.textContent = status.total_zmq_messages.toLocaleString();
        statEhvHits.textContent = status.eindhoven_hits.toLocaleString();
        
        // Update connection display status
        if (status.is_using_fallback) {
            connectionStatusDot.className = 'status-dot warning pulsing';
            connectionStatusLbl.textContent = 'FALLBACK MODE (MOCK STREAM)';
        } else if (status.connected) {
            connectionStatusDot.className = 'status-dot pulsing';
            connectionStatusLbl.textContent = 'LIVE NDOV ZeroMQ';
        } else {
            connectionStatusDot.className = 'status-dot danger';
            connectionStatusLbl.textContent = 'OFFLINE (STREAM LOST)';
        }
        
        lastUpdatedLbl.textContent = `Last Synchronized: ${status.dutch_time}`;
    } catch (e) {
        connectionStatusDot.className = 'status-dot danger';
        connectionStatusLbl.textContent = 'BACKEND DISCONNECTED';
    }
}

// Fetch Delay Averages and Percentages
async function fetchStats() {
    try {
        const response = await fetch(API_STATS);
        if (!response.ok) throw new Error('Network error');
        const stats = await response.json();
        
        statAvgDelay.textContent = `${stats.average_delay_minutes.toFixed(1)} mins`;
        statOntimePct.textContent = `${stats.on_time_percentage}%`;
    } catch (e) {
        console.warn('Failed to load stats:', e);
    }
}

// Fetch Live Departures Data
async function fetchDepartures() {
    try {
        const response = await fetch(API_DEPARTURES);
        if (!response.ok) throw new Error('Network error');
        departuresList = await response.json();
        
        renderBoard();
        extractAlerts();
    } catch (e) {
        console.error('Failed to load departures:', e);
    }
}

// Process and Group departures by Platform A-N
function renderBoard() {
    // Basic filtering from search bar
    const query = searchFilterStr.trim().toLowerCase();
    const filtered = departuresList.filter(dep => {
        if (!query) return true;
        const lineMatch = dep.line.toLowerCase().includes(query);
        const destMatch = dep.destination.toLowerCase().includes(query);
        const platformMatch = dep.platform.toLowerCase().includes(query);
        return lineMatch || destMatch || platformMatch;
    });

    // Grouping by platforms (A to N)
    const platformGroups = {};
    
    // Define all 13 official Eindhoven Station quays/platforms (A through N, skipping I)
    const officialPlatforms = [
        'Platform A', 'Platform B', 'Platform C', 'Platform D', 
        'Platform E', 'Platform F', 'Platform G', 'Platform H', 
        'Platform J', 'Platform K', 'Platform L', 'Platform M', 'Platform N'
    ];
    
    // Initialize platform containers
    officialPlatforms.forEach(p => {
        platformGroups[p] = [];
    });

    // Push filtered departures to groups
    filtered.forEach(dep => {
        const plat = dep.platform;
        if (!platformGroups[plat]) {
            platformGroups[plat] = [];
        }
        platformGroups[plat].push(dep);
    });

    // Clear loading state
    platformsContainer.innerHTML = '';

    // Render each platform card
    let cardsRendered = 0;
    
    for (const [platformName, list] of Object.entries(platformGroups)) {
        // Find stop code of this platform from data if available, else deduce
        const firstDep = list[0];
        let stopCode = firstDep ? firstDep.stop_code : '';
        if (!stopCode) {
            // Deduce stop code offset from Platform letter
            const letter = platformName.replace('Platform ', '');
            const letters = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J', 'K', 'L', 'M', 'N'];
            const idx = letters.indexOf(letter);
            if (idx !== -1) {
                stopCode = (64000010 + idx).toString();
            }
        }

        const card = document.createElement('div');
        card.className = 'platform-card';

        // Formulate header
        const letterBadge = platformName.replace('Platform ', '');
        const headerHTML = `
            <div class="platform-header">
                <div class="platform-identity">
                    <div class="platform-badge">${letterBadge}</div>
                    <div>
                        <h2>${platformName}</h2>
                        <span class="platform-quay-code">${stopCode}</span>
                    </div>
                </div>
                <div class="departures-count-badge">${list.length} departure${list.length !== 1 ? 's' : ''}</div>
            </div>
        `;
        
        let bodyHTML = '';
        if (list.length === 0) {
            bodyHTML = `
                <div class="empty-platform">
                    <i class="fa-solid fa-bus"></i>
                    <span>No scheduled departures</span>
                </div>
            `;
        } else {
            bodyHTML = '<div class="departures-list">';
            // Limit to top 5 departures to fit beautifully in the layout
            const top5 = list.slice(0, 5);
            top5.forEach(dep => {
                const operatorClass = dep.operator.toLowerCase();
                
                // Color code delays
                let delayClass = 'on-time';
                let delayText = 'on time';
                if (dep.delay > 0) {
                    delayText = `+${dep.delay} min`;
                    delayClass = dep.delay >= 5 ? 'significant-delay' : 'slight-delay';
                }

                // Status text styling
                const statusStr = dep.status.toUpperCase();
                let statusClass = '';
                if (statusStr === 'DRIVING') statusClass = 'driving';
                if (statusStr === 'ARRIVED') statusClass = 'arrived';

                // Display expected time next to planned if delayed
                let timesDisplayHTML = `<span class="planned-time">${dep.planned_time}</span>`;
                if (dep.delay > 0) {
                    timesDisplayHTML = `
                        <span class="planned-time">${dep.expected_time}</span>
                        <span class="expected-time">${dep.planned_time}</span>
                    `;
                }

                // Check for terminus marker
                const terminusMarker = dep.is_terminus ? '<span class="terminus-tag">Terminus</span>' : '';

                bodyHTML += `
                    <div class="dep-row ${operatorClass}">
                        <div class="dep-left">
                            <span class="line-code">${dep.line}</span>
                            <div class="dep-destination">
                                ${dep.destination}
                                ${terminusMarker}
                            </div>
                        </div>
                        <div class="dep-right">
                            <div class="dep-times">
                                ${timesDisplayHTML}
                            </div>
                            <span class="dep-delay ${delayClass}">${delayText}</span>
                            <span class="dep-status ${statusClass}">${dep.status.toLowerCase()}</span>
                        </div>
                    </div>
                `;
            });
            bodyHTML += '</div>';
        }

        card.innerHTML = headerHTML + bodyHTML;
        platformsContainer.appendChild(card);
        cardsRendered++;
    }

    if (cardsRendered === 0) {
        platformsContainer.innerHTML = `
            <div class="loading-state">
                <i class="fa-solid fa-circle-info" style="font-size: 32px; color: var(--text-secondary);"></i>
                <p>No platforms match the search filter.</p>
            </div>
        `;
    }
}

// Extract Alerts/Disruptions from departure feeds
function extractAlerts() {
    const activeAlerts = departuresList
        .filter(dep => dep.alert && dep.alert.trim() !== '')
        .map(dep => `[Line ${dep.line} to ${dep.destination}]: ${dep.alert}`);
    
    if (activeAlerts.length > 0) {
        disruptionBanner.classList.remove('hidden');
        // Join active alert text
        disruptionText.textContent = [...new Set(activeAlerts)].join('  •  ');
    } else {
        disruptionBanner.classList.add('hidden');
    }
}

// Filter triggers
filterInput.addEventListener('input', (e) => {
    searchFilterStr = e.target.value;
    renderBoard();
});

// CSV and JSON Exports
btnExportCsv.addEventListener('click', () => {
    window.location.href = '/api/export?format=csv';
});

btnExportJson.addEventListener('click', () => {
    window.location.href = '/api/export?format=json';
});

// App Initialization
function init() {
    startClock();
    
    // Immediate fetches
    fetchStatus();
    fetchStats();
    fetchDepartures();
    
    // Live update intervals
    setInterval(fetchStatus, 3000);
    setInterval(fetchStats, 3000);
    setInterval(fetchDepartures, 3000);
}

// Kickstart
document.addEventListener('DOMContentLoaded', init);
