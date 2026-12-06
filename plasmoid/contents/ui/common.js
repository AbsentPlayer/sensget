.pragma library

// SensGet – gemeinsame Logik für das Widget (Plasma 5 und 6)

var URL = "http://127.0.0.1:47654/stats.json";
var GPU_URL = "http://127.0.0.1:47654/gpu";

function fetchStats(cb) {
    var xhr = new XMLHttpRequest();
    xhr.open("GET", URL, true);
    xhr.timeout = 3000;
    xhr.onload = function () {
        if (xhr.status === 200) {
            try {
                cb(JSON.parse(xhr.responseText));
            } catch (e) {
                cb(null);
            }
        } else {
            cb(null);
        }
    };
    xhr.onerror = function () { cb(null); };
    xhr.ontimeout = function () { cb(null); };
    try {
        xhr.send();
    } catch (e) {
        cb(null);
    }
}

function isNum(v) {
    return (v !== null && v !== undefined);
}

function fmtTemp(t) {
    return isNum(t) ? Math.round(t) + "\u00B0C" : "\u2013";
}

// Farb-Skala für Auslastungen: 0-50 grün, 50-70 gelb, 70-80 orange, >80 rot
function scaleColor(v) {
    if (!isNum(v) || v < 0) return "#5a5f72";
    if (v <= 50) return "#57c778";
    if (v <= 70) return "#e8c341";
    if (v <= 80) return "#e88b34";
    return "#e2544f";
}

function tempColor(t) {
    if (!isNum(t)) return "#9aa0a6";
    if (t >= 85) return "#ff6b6b";
    if (t >= 70) return "#ffb454";
    return "#7bd88f";
}

function fmtGhz(mhz) {
    if (!isNum(mhz)) return "\u2013";
    if (mhz >= 1000) return (mhz / 1000).toFixed(2) + " GHz";
    return Math.round(mhz) + " MHz";
}

function fmtMhz(mhz) {
    return isNum(mhz) ? Math.round(mhz) + " MHz" : "\u2013";
}

function fmtPct(p) {
    return isNum(p) ? Math.round(p) + " %" : "\u2013";
}

function fmtRate(kbps) {
    if (!isNum(kbps)) return "\u2013";
    if (kbps >= 1000) return (kbps / 1000).toFixed(1) + " MB/s";
    return Math.round(kbps) + " KB/s";
}