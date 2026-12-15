const byId = id => document.getElementById(id);
const form = byId("preferences");
const start = byId("start");
const end = byId("end");
const editor = byId("editor");
const alerts = new Map();
const chainNames = {cinemark: "Cinemark", cinepolis: "Cinépolis"};
let chain = "";
let token;
let movie;
let editing;
let nextId = 1;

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
        button.setAttribute("aria-label", record.title);
        const [name, ...subtitle] = record.title.split(": ");
        const heading = element("b", name);
        if (subtitle.length) heading.append(element("em", subtitle.join(": ")));
        const watched = [...alerts.values()].some(w => w.url === record.url);
        const mark = element("span", watched ? "✓" : "+");
        if (watched) mark.className = "watching";
        button.append(posterArt(record.url), heading, mark);
        if (posters.has(record.url)) {
            const image = document.createElement("img");
            image.alt = "";
            image.loading = "lazy";
            image.referrerPolicy = "no-referrer";
            image.onload = () => { heading.hidden = true; };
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
    byId("email").value = watch?.email || "";
    byId("save").textContent = watch ? "Guardar cambios" : "Crear alerta";
    byId("schedule").open = false;
    form.elements.mode.value = watch?.mode || "one";
    start.value = watch?.from || record.date || captures.find(c => c.url === record.url)?.date || "";
    end.value = watch?.mode === "range" ? watch.to : "";
    setFilters(watch?.cinemas || [""], watch?.language, watch?.format);
    updateForm();
    editor.showModal();
}

function selectedCinemas() {
    return [...byId("venues").querySelectorAll("input:checked")].map(c => c.value).sort();
}

function chainRecords() {
    return captures.filter(c => c.chain === movie.chain);
}

function setFilters(cinemas, language, format) {
    const venues = byId("venues");
    venues.replaceChildren();
    const names = new Set(chainRecords().map(c => c.cinema));
    for (const name of cinemas) {
        if (name) names.add(name);
    }
    for (const name of ["", ...names]) {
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
    const records = captures.filter(c => matches(c, watch));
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
    const warning = byId("warning");
    warning.textContent = "";
    if (!byId("venues").querySelector("input:checked")) {
        warning.textContent = "Selecciona al menos un cine.";
    } else if (!watch) {
        warning.textContent = mode === "range" ? "Elige de 2 a 14 días." : "Elige un día.";
    }
    byId("save").disabled = !watch;
    showTimes(watch);
}

function showAlerts() {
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
        const actions = document.createElement("div");
        actions.className = "pair";
        const edit = element("button", "Editar");
        edit.className = "primary";
        edit.onclick = () => openEditor(watch, id);
        const remove = element("button", "Quitar");
        remove.onclick = () => { alerts.delete(id); showAlerts(); showMovies(); };
        actions.append(edit, remove);
        card.append(actions);
        list.append(card);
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
form.onchange = updateForm;
form.onsubmit = event => {
    event.preventDefault();
    const watch = preferences();
    if (!watch) return;
    for (const [id, other] of alerts) {
        if (id !== editing && JSON.stringify(watch) === JSON.stringify(other)) {
            byId("warning").textContent = "Ya tienes esta alerta.";
            return;
        }
    }
    alerts.set(editing ?? nextId++, watch);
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

const login = byId("login");
login.oncancel = event => event.preventDefault();
byId("logout").onclick = () => location.reload();
byId("signin").onsubmit = async event => {
    event.preventDefault();
    const submit = event.target.querySelector("button");
    submit.disabled = true;
    try {
        const credentials = byId("user").value + ":" + byId("password").value;
        const encoded = btoa(String.fromCharCode(...new TextEncoder().encode(credentials)));
        const response = await fetch("/api/token", {
            method: "POST", credentials: "omit", headers: {Authorization: "Basic " + encoded}
        });
        if (response.status === 401) {
            byId("loginError").textContent = "Usuario o contraseña incorrectos.";
            return;
        }
        if (!response.ok) throw new Error("Sign-in unavailable");
        token = (await response.json()).access_token;
        byId("loginError").textContent = "";
        login.close();
        byId("logout").hidden = false;
        refresh();
    } catch {
        byId("loginError").textContent = "No pudimos iniciar sesión. Inténtalo de nuevo.";
    } finally {
        byId("password").value = "";
        submit.disabled = false;
    }
};

async function refresh() {
    try {
        const response = await fetch("/api/schedules", {
            cache: "no-store", headers: {Authorization: "Bearer " + token}
        });
        if (response.status === 401) {
            token = null;
            byId("loginError").textContent = "Tu sesión venció. Vuelve a ingresar.";
            login.showModal();
            return;
        }
        if (!response.ok) throw new Error("Database unavailable");
        const records = await response.json();
        if (JSON.stringify(records) !== JSON.stringify(captures)) {
            captures = records;
            showMovies();
            if (editor.open) {
                setFilters(selectedCinemas(), byId("language").value, byId("format").value);
                showTimes(preferences());
            }
        }
        byId("status").textContent = records.length ? "" : "Aún no hay funciones guardadas.";
    } catch {
        byId("status").textContent = captures?.length
            ? "No pudimos actualizar. Mostramos la última cartelera guardada."
            : "No pudimos cargar la cartelera. Reintentaremos en 15 segundos.";
    } finally {
        if (token) setTimeout(refresh, 15000);
    }
}

showAlerts();
if (captures === null) {
    byId("status").textContent = "Cargando cartelera…";
    login.showModal();
} else {
    showMovies();
}
