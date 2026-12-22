const byId = id => document.getElementById(id);
const form = byId("preferences");
const start = byId("start");
const end = byId("end");
const editor = byId("editor");
const alerts = new Map();
let directory = {};
const cloud = /*CLOUD*/false;
const emailEnabled = /*EMAIL*/false;
const live = captures === null;
const picker = byId("picker");
const venueSearch = byId("venueSearch");
const notice = byId("notice");
const storagePrefix = "suscine.alert.";
const chainNames = {cinemark: "Cinemark", cinepolis: "Cinépolis"};
let chain = "";
let movie;
let editing;
let nextId = 1;
let etag;

function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
}

function dateLabel(day) {
    return new Date(day + "T12:00:00").toLocaleDateString("es-CL", {dateStyle: "medium"});
}

function plusDays(day, days) {
    const date = new Date(day + "T00:00:00Z");
    date.setUTCDate(date.getUTCDate() + days);
    return date.toISOString().slice(0, 10);
}

function dateWindow(mode, first, last) {
    if (mode === "any") return {from: "", to: ""};
    if (!first) return null;
    if (mode === "one") return {from: first, to: first};
    if (!last || last <= first || last > plusDays(first, 13)) return null;
    return {from: first, to: last};
}

function normalize(text) {
    return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

function showMovies() {
    const query = normalize(byId("search").value.trim());
    const grid = byId("movies");
    grid.replaceChildren();
    const posters = new Map();
    for (const record of captures || []) {
        if (record.poster_url) posters.set(record.url, record.poster_url);
    }
    const seen = new Set();
    let headingChain;
    const multiple = new Set((captures || []).map(c => c.chain)).size > 1;
    byId("chains").hidden = !multiple;
    if (!multiple) chain = "";
    for (const button of byId("chains").children) {
        button.setAttribute("aria-pressed", String(button.dataset.chain === chain));
    }
    for (const record of captures || []) {
        if (chain && chain !== record.chain) continue;
        if (seen.has(record.url) || !normalize(record.title).includes(query)) continue;
        if (!chain && multiple && headingChain !== record.chain) {
            headingChain = record.chain;
            grid.append(element("h2", chainNames[headingChain]));
        }
        seen.add(record.url);
        const button = document.createElement("button");
        button.className = "poster";
        button.dataset.provider = record.chain || "cinemark";
        button.setAttribute("aria-label", record.title);
        const [name, ...subtitle] = record.title.split(": ");
        const heading = element("b", name);
        if (subtitle.length) heading.append(element("em", subtitle.join(": ")));
        const watched = [...alerts.values()].some(w => w.url === record.url);
        const mark = element("span", watched ? "✓" : "+");
        if (watched) mark.className = "watching";
        button.append(posterArt(record.url), heading);
        if (!cloud || emailEnabled || watched) button.append(mark);
        if (posters.has(record.url)) {
            const image = document.createElement("img");
            image.alt = "";
            image.loading = "lazy";
            image.referrerPolicy = "no-referrer";
            image.onload = () => {
                heading.hidden = true;
                if (/\bInfinity Vision$/i.test(record.title)) {
                    button.append(element("small", "Infinity Vision"));
                }
            };
            image.onerror = () => image.remove();
            image.src = posters.get(record.url);
            button.append(image);
        }
        button.onclick = () => openEditor(record);
        grid.append(button);
    }
    if (!seen.size && query) grid.textContent = "Sin coincidencias.";
}

function setOptions(id, values, current = "") {
    const select = byId(id);
    const options = [...new Set([...values, current].filter(Boolean))].sort();
    select.replaceChildren(new Option("Cualquiera", ""), ...options.map(v => new Option(v, v)));
    select.value = current;
}

function openEditor(record, id = null) {
    movie = record;
    byId("chainName").textContent = chainNames[record.chain] || "Cinemark";
    editing = id;
    const watch = alerts.get(id);
    byId("title").textContent = record.title;
    const browsing = cloud && !emailEnabled && !watch;
    byId("email").parentElement.hidden = browsing;
    byId("email").disabled = browsing;
    byId("save").hidden = browsing;
    if (cloud && !emailEnabled) byId("mailHint").textContent = "La creación de alertas está en pausa.";
    if (emailEnabled) {
        byId("mailHint").textContent = watch?.delivery ? "Para cambiar tu correo, crea otra alerta."
            : watch ? "Esta alerta se guardó sin envío de correos."
            : "Te enviaremos un enlace para confirmar tu correo.";
    }
    byId("email").readOnly = Boolean(watch?.delivery);
    byId("email").value = watch?.email || "";
    byId("save").textContent = watch ? "Guardar cambios" : "Crear alerta";
    byId("schedule").open = browsing;
    picker.open = false;
    venueSearch.value = "";
    form.elements.mode.value = watch?.mode || "one";
    start.value = watch?.from || record.date || captures?.find(c => c.url === record.url)?.date || "";
    end.value = watch?.mode === "range" ? watch.to : "";
    setFilters(watch?.cinemas || [""], watch?.language, watch?.format);
    updateForm();
    editor.showModal();
}

function selectedCinemas() {
    return [...byId("venues").querySelectorAll("input:checked")].map(c => c.value).sort();
}

function chainRecords() {
    return (captures || []).filter(c => c.chain === movie.chain);
}

function filterVenues() {
    const query = normalize(venueSearch.value.trim());
    let matches = 0;
    for (const label of byId("venues").children) {
        label.hidden = !normalize(label.textContent).includes(query);
        if (!label.hidden) matches++;
    }
    byId("noVenues").hidden = matches > 0;
}

venueSearch.oninput = filterVenues;
venueSearch.onkeydown = event => {
    if (event.key === "Enter") {
        event.preventDefault();
        byId("venues").querySelector("label:not([hidden]) input")?.click();
    }
};
byId("done").onclick = () => {
    picker.open = false;
    byId("venueSummary").focus();
};
picker.ontoggle = () => {
    if (!picker.open) {
        venueSearch.value = "";
        filterVenues();
    }
};
editor.oncancel = event => {
    if (form.inert) event.preventDefault();
    if (picker.open) {
        event.preventDefault();
        byId("done").click();
    }
};

function setFilters(cinemas, language, format) {
    const venues = byId("venues");
    venues.replaceChildren();
    const names = new Set(chainRecords().map(c => c.cinema));
    const extra = (directory[movie.chain] || []).filter(name => !names.has(name));
    byId("venueNote").hidden = !extra.length;
    for (const name of [...cinemas, ...extra]) {
        if (name) names.add(name);
    }
    for (const name of ["", ...[...names].sort((a,b) => a.localeCompare(b, "es"))]) {
        const label = document.createElement("label");
        const check = document.createElement("input");
        check.type = "checkbox";
        check.value = name;
        check.checked = cinemas.includes(name);
        check.onchange = () => {
            if (!check.checked) return;
            for (const other of venues.querySelectorAll("input")) {
                if (other !== check && (!name || !other.value)) other.checked = false;
            }
        };
        label.append(check, name || "Todos");
        venues.append(label);
    }
    filterVenues();
    const times = chainRecords().flatMap(c => c.times || []);
    if (movie.chain === "cinepolis") {
        setOptions("language", times.map(t => t[2]), language);
        setOptions("format", times.map(t => t[1]), format);
        return;
    }
    setOptions("language", ["Doblada", "Subtitulada", ...times.map(t => t[2])], language);
    setOptions("format", ["2D", "3D", "XD", "DBOX", "PREMIER", "INFINITY VISION",
        ...times.map(t => t[1])], format);
}

function preferences() {
    const mode = form.elements.mode.value;
    const dates = dateWindow(mode, start.value, end.value);
    const cinemas = selectedCinemas();
    if (!dates || !cinemas.length) return null;
    return {
        chain: movie.chain, url: movie.url, title: movie.title, mode, ...dates, cinemas,
        language: byId("language").value, format: byId("format").value,
        email: byId("email").value.trim()
    };
}

function matches(record, watch) {
    return record.url === watch.url &&
        (watch.cinemas.includes("") || watch.cinemas.includes(record.cinema)) &&
        (!watch.from || (watch.from <= record.date && record.date <= watch.to));
}

function showTimes(watch) {
    const times = byId("times");
    times.replaceChildren();
    if (!watch) return;
    const records = (captures || []).filter(c => matches(c, watch));
    const cinemas = watch.cinemas.includes("") ? new Set(chainRecords().map(c => c.cinema)) : new Set(watch.cinemas);
    const dayCount = watch.from
        ? 1 + (Date.parse(watch.to) - Date.parse(watch.from)) / 86400000
        : new Set(records.map(c => c.date)).size;
    for (const record of records) {
        const header = element("p", record.cinema + " · " + dateLabel(record.date));
        times.append(header);
        const rows = record.times?.filter(([,format,language]) =>
            (!watch.language || language === watch.language) && (!watch.format || format === watch.format));
        if (!rows) {
            times.append(element("small", "Horarios sin verificar"));
            continue;
        }
        if (!rows.length) times.append(element("small", "Sin funciones para esta selección"));
        for (const [hour, format, language] of rows) {
            const row = document.createElement("div");
            row.append(element("b", hour), " · " + (format || "Formato sin informar") + " · " + language);
            times.append(row);
        }
        const stamp = new Date(record.observed_at).toLocaleString("es-CL", {
            dateStyle: "short", timeStyle: "short", timeZone: "America/Santiago"
        });
        times.append(element("small", "Última confirmación · " + stamp));
    }
    if (!records.length || records.length < cinemas.size * dayCount) {
        times.append(element("p", records.length ? "Hay fechas o cines sin verificar." : "Horarios sin verificar."));
    }
}

function updateForm() {
    const mode = form.elements.mode.value;
    byId("dates").hidden = start.disabled = mode === "any";
    byId("until").hidden = end.disabled = mode !== "range";
    byId("fromLabel").textContent = mode === "range" ? "Desde" : "Día";
    if (start.value && mode === "range") {
        end.min = plusDays(start.value, 1);
        end.max = plusDays(start.value, 13);
    }
    const watch = preferences();
    const selected = selectedCinemas();
    byId("venueSummary").textContent = selected.includes("") ? "Todos los cines"
        : selected.length > 1 ? selected.length + " cines seleccionados"
        : selected[0] || "Selecciona un cine";
    const warning = byId("warning");
    warning.textContent = "";
    if (!selected.length) {
        warning.textContent = "Selecciona al menos un cine.";
    } else if (!watch) {
        warning.textContent = mode === "range" ? "Elige de 2 a 14 días." : "Elige un día.";
    }
    byId("save").disabled = !watch;
    if (byId("schedule").open) showTimes(watch);
}

async function subscription(method, token, watch) {
    const headers = {};
    if (token) headers["X-Subscription-Token"] = token;
    if (watch) headers["Content-Type"] = "application/json";
    const confirming = method === "CONFIRM";
    if (confirming) method = "POST";
    const response = await fetch(confirming ? "/subscriptions/confirm" : "/subscriptions", {
        method, headers, body: JSON.stringify(watch), cache: "no-store"
    });
    if (response.status === 404) return null;
    if (response.status === 403) throw new Error("Alertas en pausa para esta cadena.");
    if (response.status === 409) throw new Error("Ya existe una alerta con estos datos.");
    if (response.status === 429) {
        throw new Error("Se alcanzó el límite de correos de confirmación. Inténtalo en una hora.");
    }
    if (response.status === 422) throw new Error("Revisa el correo y las preferencias.");
    if (!response.ok) throw new Error("No pudimos guardar los cambios. Inténtalo de nuevo.");
    return response.json();
}

function forget(token) {
    alerts.delete(token);
    if (live) localStorage.removeItem(storagePrefix + token);
}

async function restoreAlerts() {
    const params = new URLSearchParams(location.hash.slice(1));
    const linked = params.get("alerta")?.match(/^[A-Za-z0-9_-]{43}$/)?.[0];
    const challenge = params.get("confirmar");
    if (linked) {
        history.replaceState(null, "", location.pathname);
        showSaved(true);
    }
    const tokens = new Set(Object.keys(localStorage)
        .filter(key => key.startsWith(storagePrefix)).map(key => key.slice(storagePrefix.length)));
    if (linked) {
        tokens.add(linked);
        notice.textContent = "Tu enlace privado corresponde a la primera alerta.";
        if (challenge && confirm("¿Quieres confirmar tu correo y activar esta alerta?")) {
            try {
                const active = await subscription("CONFIRM", challenge);
                notice.textContent = active ? "¡Alerta confirmada!" :
                    "Este enlace ya se usó o venció. Si sigue pendiente, cancela y crea la alerta de nuevo.";
            } catch {
                notice.textContent = "No pudimos confirmar tu correo. Vuelve a abrir el enlace.";
            }
        }
    }
    for (const token of tokens) {
        try {
            const watch = await subscription("GET", token);
            if (watch) {
                if (watch.id) {
                    for (const [other, saved] of alerts) {
                        if (other !== token && saved.id === watch.id) forget(other);
                    }
                }
                alerts.set(token, watch);
                localStorage.setItem(storagePrefix + token, watch.delivery || "1");
            } else {
                forget(token);
                if (token === linked) notice.textContent = "Esta alerta ya no está disponible.";
            }
        } catch {
            notice.textContent = "No pudimos cargar tus alertas. Vuelve a intentarlo.";
        }
    }
    showAlerts(linked);
    if (captures && tokens.size) showMovies();
}

function showAlerts(linked) {
    const list = byId("alerts");
    list.replaceChildren();
    byId("count").textContent = alerts.size || "";
    if (!alerts.size) list.textContent = "Aún no has creado alertas.";
    for (const [id, watch] of alerts) {
        const card = document.createElement("article");
        card.className = "watch";
        const period = watch.mode === "any" ? "Cualquier fecha" : watch.mode === "range"
            ? dateLabel(watch.from) + " – " + dateLabel(watch.to) : dateLabel(watch.from);
        const label = element("small", chainNames[watch.chain] || "Cinemark");
        label.className = "chain";
        card.append(label, element("h3", watch.title), element("div", period),
            element("div", watch.cinemas.join(", ") || "Todos los cines"),
            element("small", [watch.language || "Cualquier idioma", watch.format || "Cualquier formato"].join(" · ")));
        if (watch.email) card.append(element("small", watch.email));
        if (watch.delivery) card.append(element("small", watch.delivery === "active"
            ? "Correo confirmado" : "Pendiente de confirmación · Revisa tu correo"));
        else if (emailEnabled) card.append(element("small", "Sin envío · Crea una nueva alerta para recibir correos"));
        const actions = document.createElement("div");
        actions.className = "pair";
        const edit = element("button", "Editar");
        edit.className = "primary";
        edit.onclick = () => openEditor(watch, id);
        const remove = element("button", "Cancelar alerta");
        remove.onclick = async () => {
            remove.disabled = true;
            try {
                if (live) await subscription("DELETE", id);
                forget(id);
                notice.textContent = "Alerta cancelada.";
                showAlerts();
                showMovies();
            } catch {
                notice.textContent = "No pudimos cancelar la alerta. Inténtalo de nuevo.";
                remove.disabled = false;
            }
        };
        if (watch.paused) {
            card.append(element("small", "Alertas en pausa para esta cadena."));
        } else {
            actions.append(edit);
        }
        actions.append(remove);
        card.append(actions);
        if (live) {
            const link = element("button", "Copiar enlace privado");
            link.className = "link";
            link.onclick = async () => {
                try {
                    await navigator.clipboard.writeText(location.origin + "/#alerta=" + id);
                    notice.textContent = "Enlace copiado. Guárdalo para editar o cancelar esta alerta.";
                } catch {
                    notice.textContent = "Permite el acceso al portapapeles para copiar el enlace.";
                }
            };
            card.append(link);
        }
        if (linked === id) list.prepend(card);
        else list.append(card);
    }
}

function showSaved(saved) {
    byId("catalog").hidden = saved;
    byId("watches").hidden = !saved;
    byId("browse").setAttribute("aria-pressed", String(!saved));
    byId("saved").setAttribute("aria-pressed", String(saved));
}

form.querySelector('[value="range"]').onchange = () => {
    if (start.value && !end.value) end.value = plusDays(start.value, 1);
};
start.onchange = () => {
    if (start.value && end.value <= start.value) end.value = plusDays(start.value, 1);
};
byId("schedule").ontoggle = () => {
    if (byId("schedule").open) showTimes(preferences());
};
form.onchange = updateForm;
form.onsubmit = async event => {
    event.preventDefault();
    if (cloud && !emailEnabled && !editing) return;
    const watch = preferences();
    if (!watch) return;
    for (const [id, other] of alerts) {
        if (id !== editing && JSON.stringify(watch) === JSON.stringify(other)) {
            byId("warning").textContent = "Ya tienes esta alerta.";
            return;
        }
    }
    if (live) {
        if (form.inert) return;
        try {
            localStorage.setItem("suscine.check", "1");
            localStorage.removeItem("suscine.check");
        } catch {
            byId("warning").textContent = "Permite el almacenamiento local para guardar tu alerta.";
            return;
        }
        form.inert = true;
        byId("save").disabled = true;
        try {
            const result = await subscription(editing ? "PUT" : "POST", editing, watch);
            if (!result) {
                forget(editing);
                notice.textContent = "Esta alerta ya no está disponible.";
            } else {
                alerts.set(result.token, result.watch);
                localStorage.setItem(storagePrefix + result.token, result.watch.delivery || "1");
                notice.textContent = editing ? "Cambios guardados." : result.watch.delivery
                    ? "Revisa tu correo y confirma tu alerta dentro de 24 horas." : "Alerta guardada.";
            }
        } catch (error) {
            byId("warning").textContent = error.message;
            return;
        } finally {
            form.inert = false;
            byId("save").disabled = false;
        }
    } else {
        alerts.set(editing ?? nextId++, watch);
    }
    editor.close();
    showAlerts();
    showMovies();
    showSaved(true);
};
byId("close").onclick = () => editor.close();
byId("chains").onclick = event => {
    if (event.target.dataset.chain === undefined) return;
    chain = event.target.dataset.chain;
    showMovies();
};
byId("search").oninput = showMovies;
byId("about").onclick = () => byId("help").showModal();
byId("browse").onclick = () => showSaved(false);
byId("saved").onclick = () => showSaved(true);

const refreshDelay = cloud ? 5 * 60_000 : 15_000;
let refreshTimer;
let refreshing = false;

async function refresh() {
    clearTimeout(refreshTimer);
    if (document.hidden || refreshing) return;
    refreshing = true;
    let delay = refreshDelay;
    try {
        const headers = etag ? {"If-None-Match": etag} : {};
        const response = await fetch("/cartelera.json", {cache: "no-store", headers});
        if (response.status === 304) {
            byId("status").textContent = captures.length ? "" : "Aún no hay funciones guardadas.";
            return;
        }
        if (!response.ok) throw new Error("Database unavailable");
        const records = await response.json();
        etag = response.headers.get("ETag");
        if (JSON.stringify(records) !== JSON.stringify(captures)) {
            captures = records;
            showMovies();
            if (editor.open) {
                setFilters(selectedCinemas(), byId("language").value, byId("format").value);
                if (byId("schedule").open) showTimes(preferences());
            }
        }
        byId("status").textContent = records.length ? "" : "Aún no hay funciones guardadas.";
    } catch {
        delay = 15_000;
        byId("status").textContent = captures?.length
            ? "No pudimos actualizar. Mostramos la última cartelera guardada."
            : "No pudimos cargar la cartelera. Reintentaremos en 15 segundos.";
    } finally {
        refreshing = false;
        if (!document.hidden) refreshTimer = setTimeout(refresh, delay);
    }
}

showAlerts();
if (live) {
    fetch("/cines.json").then(response => response.json()).then(data => {
        directory = data;
        if (editor.open) setFilters(selectedCinemas(), byId("language").value, byId("format").value);
    }).catch(() => { directory = {}; });
    if (emailEnabled) byId("mailInfo").textContent = "Confirma tu correo para recibir avisos de nuevas funciones.";
    byId("alertInfo").textContent = emailEnabled
        ? "Confirma tu correo para activar cada alerta. Puedes cancelarla cuando quieras."
        : "Alertas de este navegador. Guarda tu enlace privado para gestionar la alerta desde otro navegador. Aún no enviamos correos.";
    if (cloud) {
        byId("helpTitle").textContent = "Acerca de Suscine";
        byId("about").setAttribute("aria-label", "Acerca de Suscine");
        if (!emailEnabled) {
            byId("alertInfo").textContent = "La creación de alertas está en pausa. Usa tu enlace privado para gestionar una alerta existente.";
            byId("mailInfo").parentElement.textContent = "Consulta los horarios guardados en hora de Santiago. La creación de alertas está en pausa.";
        }
    }
    restoreAlerts().catch(() => { notice.textContent = "No se pudo acceder al almacenamiento local."; });
    window.addEventListener("hashchange", restoreAlerts);
    window.addEventListener("storage", event => {
        if (event.key?.startsWith(storagePrefix)) {
            if (!event.newValue) alerts.delete(event.key.slice(storagePrefix.length));
            restoreAlerts();
        }
    });
    byId("status").textContent = "Cargando cartelera…";
    document.addEventListener("visibilitychange", refresh);
    refresh();
} else {
    showMovies();
}
