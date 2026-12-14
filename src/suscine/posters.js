// Original, deterministic print-style artwork. No remote poster requests.
function posterArt(url) {
    const themes = [
        ["behemoth", "#592c58", "#fa8d75", "#ffd4af", 0],
        ["duna", "#be432a", "#ffbb65", "#ffe0a0", 1],
        ["ebenezer", "#102c4b", "#6baeb4", "#fff2ce", 2],
        ["angel", "#753d36", "#ffcc8b", "#ffedcb", 3],
        ["hechizo", "#134446", "#97ba78", "#fafaad", 2],
        ["hambre", "#671d1c", "#fc7b39", "#ffd887", 3],
        ["puedes", "#173a66", "#8abbff", "#dddfff", 0],
        ["amor", "#a71c3c", "#ff8497", "#ffe4d0", 4],
        ["spider", "#302370", "#ff5b47", "#ffd18c", 4]
    ];
    let seed = 1;
    for (const char of url) seed = (seed * 31 + char.charCodeAt(0)) >>> 0;
    function random() {
        seed = (1664525 * seed + 1013904223) >>> 0;
        return seed / 4294967296;
    }
    const [,sky, horizon, light, style] = themes.find(t => url.includes(t[0])) || themes[seed % themes.length];
    const canvas = document.createElement("canvas");
    canvas.width = 400;
    canvas.height = 600;
    canvas.setAttribute("aria-hidden", "true");
    const ctx = canvas.getContext("2d");
    const gradient = ctx.createLinearGradient(0, 0, 0, 400);
    gradient.addColorStop(0, sky);
    gradient.addColorStop(0.7, horizon);
    gradient.addColorStop(1, sky);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 400, 600);
    ctx.fillStyle = light;
    for (let i = 0; i < 75; i++) ctx.fillRect(random()*400, random()*270, 2, 2);
    const x = 125 + random()*150;
    ctx.beginPath();
    ctx.arc(x, 202, style === 1 ? 124 : 81, 0, 2*Math.PI);
    ctx.fill();
    if (style === 0) {
        for (let i = 0; i < 6; i++) {
            ctx.beginPath();
            ctx.ellipse(x, 202, 105 + i*15, 36 + i*10, -0.56, 0, Math.PI*2);
            ctx.strokeStyle = light;
            ctx.stroke();
        }
    }
    for (let layer = 0; layer < 4; layer++) {
        ctx.fillStyle = [sky+"80",sky, "#271e2c", "#111118"][layer];
        const phase = random()*6;
        const base = 272 + layer * 48;
        const frequency = style === 1 ? 0.012 : 0.022;
        for (let i = 0; i < 400; i++) {
            const y = base + Math.sin(i*frequency + phase)*42 + random()*3;
            ctx.fillRect(i, y, 1, 600-y);
            if ((style === 2 || style === 3) && i % 7 === 0) {
                const height = random()*90 + 24;
                ctx.beginPath();
                ctx.moveTo(i-13, y+22);
                ctx.lineTo(i, y-height);
                ctx.lineTo(i+13, y+22);
                ctx.fill();
            }
            if (style === 4 && i % 28 === 0) {
                const top = y - random()*110;
                ctx.fillRect(i, top, 28, 600-top);
                ctx.save();
                ctx.fillStyle = light;
                for (let j = top+6; j < base; j += 9) {
                    if (random() < 0.6) ctx.fillRect(i+10, j, 3, 4);
                }
                ctx.restore();
            }
        }
    }
    for (let i = 0; i < 11000; i++) {
        ctx.fillStyle = random() < 0.5 ? "#ffffff18" : "#0000001a";
        ctx.fillRect(random()*400, random()*600, 2, 2);
    }
    return canvas;
}
