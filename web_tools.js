/* ==========================================================================
   MOBA TACTIC — Web Interactive Hub
   1) Meta del Parche  2) Roster 133 Héroes  3) Draft Normal  4) Coach Normal
   ========================================================================== */
(function () {
    "use strict";

    const ROLE_LABELS = {
        all: "Todos",
        jungla: "Jungla",
        mid: "Mid",
        adc: "Oro",
        exp: "EXP",
        roam: "Roam",
    };

    const DRAFT_SEQUENCE = [
        // 3 bans por equipo (Modo Normal)
        { side: "blue", kind: "ban", slot: 0, label: "Ban 1 · Equipo Azul" },
        { side: "red",  kind: "ban", slot: 0, label: "Ban 1 · Equipo Rojo" },
        { side: "blue", kind: "ban", slot: 1, label: "Ban 2 · Equipo Azul" },
        { side: "red",  kind: "ban", slot: 1, label: "Ban 2 · Equipo Rojo" },
        { side: "blue", kind: "ban", slot: 2, label: "Ban 3 · Equipo Azul" },
        { side: "red",  kind: "ban", slot: 2, label: "Ban 3 · Equipo Rojo" },
        // 5 picks por equipo (1-2-2-2-2-1)
        { side: "blue", kind: "pick", slot: 0, label: "Pick 1 · Equipo Azul" },
        { side: "red",  kind: "pick", slot: 0, label: "Pick 1 · Equipo Rojo" },
        { side: "red",  kind: "pick", slot: 1, label: "Pick 2 · Equipo Rojo" },
        { side: "blue", kind: "pick", slot: 1, label: "Pick 2 · Equipo Azul" },
        { side: "blue", kind: "pick", slot: 2, label: "Pick 3 · Equipo Azul" },
        { side: "red",  kind: "pick", slot: 2, label: "Pick 3 · Equipo Rojo" },
        { side: "red",  kind: "pick", slot: 3, label: "Pick 4 · Equipo Rojo" },
        { side: "blue", kind: "pick", slot: 3, label: "Pick 4 · Equipo Azul" },
        { side: "blue", kind: "pick", slot: 4, label: "Pick 5 · Equipo Azul" },
        { side: "red",  kind: "pick", slot: 4, label: "Pick 5 · Equipo Rojo" },
    ];

    let PACK = null;
    let HERO_BY_ID = {};
    let HERO_IMGS = {};

    const CDN_BASE = "https://cdn.mobatactic.com";

    function heroIconSrc(id) {
        return `assets/heroes/${id}_icon.png`;
    }

    function heroIconFallbackAttr(id) {
        return `onerror="this.onerror=null;this.src='${CDN_BASE}/assets/heroes/${esc(id)}_portrait.png';"`;
    }

    function esc(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function roleText(roles) {
        return (roles || []).map((r) => ROLE_LABELS[r] || r).join(" · ");
    }

    // -----------------------------------------------------------------------
    // 0) TABS NAVIGATION
    // -----------------------------------------------------------------------
    function initTabs() {
        const tabs = document.querySelectorAll(".hub-tab");
        const panels = document.querySelectorAll(".hub-panel");
        tabs.forEach((btn) => {
            btn.addEventListener("click", () => {
                const target = btn.getAttribute("data-tab");
                tabs.forEach((t) => t.classList.toggle("active", t === btn));
                panels.forEach((p) => p.classList.toggle("active", p.id === `panel-${target}`));
                if (target === "coach") {
                    requestAnimationFrame(renderCoachCanvas);
                }
            });
        });
    }

    // -----------------------------------------------------------------------
    // 1) META DEL PARCHE ACTUALIZADO
    // -----------------------------------------------------------------------
    let metaChangeFilter = "all";

    function renderMeta() {
        if (!PACK) return;
        const m = PACK.meta;
        const head = document.getElementById("metaHeadCard");
        if (head) {
            head.innerHTML = `
                <div class="meta-head-top">
                    <span class="meta-tag">${esc(m.season || "MLBB")}</span>
                    <span class="meta-tag meta-tag-sub">Parche ${esc(m.patch || "")}</span>
                    <span class="meta-tag meta-tag-sub">Actualizado: ${esc(m.updated || "")}</span>
                </div>
                <p style="margin:0;color:#f1f5f9;font-size:0.9rem;line-height:1.5;">${esc(m.headline)}</p>
            `;
        }

        const bansEl = document.getElementById("metaBansList");
        if (bansEl) {
            bansEl.innerHTML = (m.bans || []).map((b) => {
                const h = HERO_BY_ID[b.hero];
                const name = h ? h.name : b.hero;
                const pct = Math.min(100, Math.max(5, Number(b.rate || 0)));
                return `
                    <div class="ban-row" data-hero-open="${esc(b.hero)}" style="cursor:pointer;">
                        <img src="${heroIconSrc(b.hero)}" ${heroIconFallbackAttr(b.hero)} alt="${esc(name)}" loading="lazy">
                        <div class="ban-bar-wrap">
                            <div class="ban-bar-top">
                                <span>${esc(name)}</span>
                                <span style="color:#fb7185;">${pct.toFixed(1)}% ban</span>
                            </div>
                            <div class="ban-bar-track"><div class="ban-bar-fill" style="width:${pct}%"></div></div>
                        </div>
                    </div>
                `;
            }).join("");
        }

        const rolesEl = document.getElementById("metaRolesList");
        if (rolesEl) {
            rolesEl.innerHTML = (m.roles || []).map((r) => {
                const picksHtml = (r.picks || []).map((p) => {
                    const h = HERO_BY_ID[p.hero];
                    const name = h ? h.name : p.hero;
                    return `
                        <span class="role-pick-chip" data-hero-open="${esc(p.hero)}">
                            <img src="${heroIconSrc(p.hero)}" ${heroIconFallbackAttr(p.hero)} alt="${esc(name)}" loading="lazy">
                            <span>${esc(name)}</span>
                            <span class="role-pick-wr">${Number(p.win || 0).toFixed(1)}%</span>
                        </span>
                    `;
                }).join("");
                return `
                    <div class="role-meta-item">
                        <div class="role-meta-title">${esc(ROLE_LABELS[r.id] || r.id)}</div>
                        <div class="role-picks-row">${picksHtml}</div>
                        <p class="role-meta-note">${esc(r.note)}</p>
                    </div>
                `;
            }).join("");
        }

        renderMetaChanges();
    }

    function renderMetaChanges() {
        const el = document.getElementById("metaChangesGrid");
        if (!el || !PACK) return;
        const list = (PACK.meta.hero_changes || []).filter((c) => {
            if (metaChangeFilter === "all") return true;
            return (c.tipo || "").toLowerCase() === metaChangeFilter;
        });
        el.innerHTML = list.map((c) => {
            const h = HERO_BY_ID[c.hero];
            const name = h ? h.name : c.hero;
            const tipo = (c.tipo || "ajuste").toLowerCase();
            const skills = (c.habilidades || []).slice(0, 3).map((s) =>
                `<li><strong>${esc(s.habilidad)}:</strong> ${esc(s.detalle)}</li>`
            ).join("");
            return `
                <div class="change-card">
                    <div class="change-card-head" data-hero-open="${esc(c.hero)}" style="cursor:pointer;">
                        <img src="${heroIconSrc(c.hero)}" ${heroIconFallbackAttr(c.hero)} alt="${esc(name)}" loading="lazy">
                        <div>
                            <div style="font-weight:700;color:#f8fafc;font-size:0.88rem;">${esc(name)}</div>
                            <div style="font-size:0.7rem;color:#94a3b8;">Parche ${esc(c.patch || PACK.meta.patch)}</div>
                        </div>
                        <span class="change-badge cb-${esc(tipo)}">${esc(tipo)}</span>
                    </div>
                    <p class="change-note">${esc(c.nota)}</p>
                    ${skills ? `<ul class="change-skills">${skills}</ul>` : ""}
                </div>
            `;
        }).join("") || `<p style="color:#94a3b8;">No hay cambios en esta categoría.</p>`;
    }

    // -----------------------------------------------------------------------
    // 2) ROSTER DE 133 HÉROES + MODAL DE DETALLE
    // -----------------------------------------------------------------------
    let rosterRole = "all";
    let rosterTier = "all";
    let rosterQuery = "";

    function renderRoster() {
        const grid = document.getElementById("rosterGrid");
        const countEl = document.getElementById("rosterCount");
        if (!grid || !PACK) return;

        const q = rosterQuery.trim().toLowerCase();
        const filtered = PACK.heroes.filter((h) => {
            if (rosterRole !== "all" && !(h.roles || []).includes(rosterRole)) return false;
            if (rosterTier !== "all" && h.tier !== rosterTier) return false;
            if (q && !h.name.toLowerCase().includes(q) && !h.id.includes(q)) return false;
            return true;
        });

        if (countEl) countEl.textContent = `${filtered.length} de ${PACK.heroes.length} héroes`;

        grid.innerHTML = filtered.map((h) => `
            <div class="hero-card" data-hero-open="${esc(h.id)}">
                <img src="${heroIconSrc(h.id)}" alt="${esc(h.name)}" loading="lazy">
                <div class="hero-card-name">${esc(h.name)}</div>
                <div class="hero-card-meta">${esc(roleText(h.roles))}</div>
                <span class="tier-dot tier-${esc(h.tier)}">Tier ${esc(h.tier)}</span>
            </div>
        `).join("") || `<p style="color:#94a3b8;grid-column:1/-1;text-align:center;">Sin coincidencias.</p>`;
    }

    function openHeroModal(heroId) {
        const h = HERO_BY_ID[heroId];
        const backdrop = document.getElementById("heroModalBackdrop");
        const box = document.getElementById("heroModalBody");
        if (!h || !backdrop || !box) return;

        const renderMiniList = (ids) => {
            if (!ids || !ids.length) return `<span style="color:#64748b;font-size:0.78rem;">Sin datos registrados</span>`;
            return ids.map((cid) => {
                const ch = HERO_BY_ID[cid];
                const nm = ch ? ch.name : cid;
                return `
                    <span class="role-pick-chip" data-hero-open="${esc(cid)}">
                        <img src="${heroIconSrc(cid)}" alt="${esc(nm)}">
                        <span>${esc(nm)}</span>
                    </span>
                `;
            }).join("");
        };

        box.innerHTML = `
            <div class="hub-modal-banner">
                <img src="${CDN_BASE}/assets/heroes/${esc(h.id)}_banner.webp" alt="" onerror="this.style.display='none'">
                <div class="hub-modal-banner-scrim"></div>
            </div>
            <div class="hub-modal-head">
                <img src="${heroIconSrc(h.id)}" ${heroIconFallbackAttr(h.id)} alt="${esc(h.name)}">
                <div>
                    <h3 style="margin:0;font-family:var(--font-heading);font-size:1.25rem;color:#fff;">${esc(h.name)}</h3>
                    <div style="font-size:0.78rem;color:#cbd5e1;margin-top:3px;">
                        ${esc((h.classes || []).join(" / "))} · ${esc(roleText(h.roles))} · ${esc(h.damage)}
                    </div>
                    <span class="tier-dot tier-${esc(h.tier)}">Tier ${esc(h.tier)} · Dif. ${esc(h.difficulty)}/5</span>
                </div>
                <button class="hub-modal-close" id="heroModalCloseBtn" aria-label="Cerrar">&times;</button>
            </div>
            <p style="font-size:0.86rem;color:#e2e8f0;line-height:1.55;margin:0 0 12px;">${esc(h.summary)}</p>
            ${h.tier_reason ? `<p style="font-size:0.8rem;color:#94a3b8;background:rgba(255,255,255,0.04);padding:10px 12px;border-radius:10px;margin:0 0 14px;"><strong>Meta actual:</strong> ${esc(h.tier_reason)}</p>` : ""}
            <div style="margin-bottom:12px;">
                <div class="coach-group-label" style="color:#34d399;">Fuerte contra</div>
                <div class="role-picks-row">${renderMiniList(h.strong_against)}</div>
            </div>
            <div>
                <div class="coach-group-label" style="color:#fb7185;">Counters rivales (Débil contra)</div>
                <div class="role-picks-row">${renderMiniList(h.weak_against)}</div>
            </div>
        `;
        backdrop.classList.add("open");
        const closeBtn = document.getElementById("heroModalCloseBtn");
        if (closeBtn) closeBtn.addEventListener("click", () => backdrop.classList.remove("open"));
    }

    // -----------------------------------------------------------------------
    // 3) SIMULADOR DE DRAFT — SOLO MODO NORMAL (5v5 · 3 Bans · Turnos clásicos)
    // -----------------------------------------------------------------------
    const draftState = {
        step: 0,
        blueBans: [null, null, null],
        redBans: [null, null, null],
        bluePicks: [null, null, null, null, null],
        redPicks: [null, null, null, null, null],
        history: [],
        roleFilter: "all",
        query: "",
    };

    function draftUsedSet() {
        const s = new Set();
        [...draftState.blueBans, ...draftState.redBans, ...draftState.bluePicks, ...draftState.redPicks]
            .filter(Boolean)
            .forEach((id) => s.add(id));
        return s;
    }

    function draftTeamSummary(picks) {
        const heroes = picks.filter(Boolean).map((id) => HERO_BY_ID[id]).filter(Boolean);
        if (!heroes.length) return "Sin picks todavía";
        let phys = 0, mag = 0;
        const roles = new Set();
        heroes.forEach((h) => {
            const d = (h.damage || "").toLowerCase();
            if (d.includes("mág")) mag++;
            else phys++;
            if (h.roles && h.roles[0]) roles.add(ROLE_LABELS[h.roles[0]] || h.roles[0]);
        });
        return `Físico: ${phys} · Mágico: ${mag} · Roles: ${Array.from(roles).join(", ")}`;
    }

    function renderDraft() {
        if (!PACK) return;
        const cur = DRAFT_SEQUENCE[draftState.step] || null;
        const turnEl = document.getElementById("draftTurnLabel");
        if (turnEl) {
            if (!cur) {
                turnEl.className = "draft-turn-label draft-turn-done";
                turnEl.textContent = "✓ Draft Normal 5v5 completado";
            } else {
                turnEl.className = `draft-turn-label ${cur.side === "blue" ? "draft-turn-blue" : "draft-turn-red"}`;
                turnEl.textContent = `Turno ${draftState.step + 1}/${DRAFT_SEQUENCE.length}: ${cur.label}`;
            }
        }

        const renderBans = (arr, side) =>
            arr.map((hid, idx) => {
                const isAct = cur && cur.side === side && cur.kind === "ban" && cur.slot === idx;
                if (hid && HERO_BY_ID[hid]) {
                    return `<div class="draft-ban-slot ${isAct ? "active-slot" : ""}" title="${esc(HERO_BY_ID[hid].name)}"><img src="${heroIconSrc(hid)}" alt=""><span class="draft-ban-x">✕</span></div>`;
                }
                return `<div class="draft-ban-slot ${isAct ? "active-slot" : ""}">B${idx + 1}</div>`;
            }).join("");

        const renderPicks = (arr, side) =>
            arr.map((hid, idx) => {
                const isAct = cur && cur.side === side && cur.kind === "pick" && cur.slot === idx;
                if (hid && HERO_BY_ID[hid]) {
                    return `<div class="draft-pick-slot ${isAct ? "active-slot" : ""}"><img src="${heroIconSrc(hid)}" alt=""><span class="draft-pick-name">${esc(HERO_BY_ID[hid].name)}</span></div>`;
                }
                return `<div class="draft-pick-slot ${isAct ? "active-slot" : ""}"><span class="draft-pick-name" style="color:#64748b;">Pick ${idx + 1}</span></div>`;
            }).join("");

        const bb = document.getElementById("draftBlueBans");
        const rb = document.getElementById("draftRedBans");
        const bp = document.getElementById("draftBluePicks");
        const rp = document.getElementById("draftRedPicks");
        if (bb) bb.innerHTML = renderBans(draftState.blueBans, "blue");
        if (rb) rb.innerHTML = renderBans(draftState.redBans, "red");
        if (bp) bp.innerHTML = renderPicks(draftState.bluePicks, "blue");
        if (rp) rp.innerHTML = renderPicks(draftState.redPicks, "red");

        const bs = document.getElementById("draftBlueSummary");
        const rs = document.getElementById("draftRedSummary");
        if (bs) bs.textContent = draftTeamSummary(draftState.bluePicks);
        if (rs) rs.textContent = draftTeamSummary(draftState.redPicks);

        const cat = document.getElementById("draftCatalog");
        if (!cat) return;
        const used = draftUsedSet();
        const q = draftState.query.trim().toLowerCase();
        const list = PACK.heroes.filter((h) => {
            if (draftState.roleFilter !== "all" && !(h.roles || []).includes(draftState.roleFilter)) return false;
            if (q && !h.name.toLowerCase().includes(q) && !h.id.includes(q)) return false;
            return true;
        });

        cat.innerHTML = list.map((h) => {
            const locked = used.has(h.id) || !cur;
            return `
                <button class="draft-hero-btn" data-draft-hero="${esc(h.id)}" ${locked ? "disabled" : ""}>
                    <img src="${heroIconSrc(h.id)}" alt="${esc(h.name)}" loading="lazy">
                    <span>${esc(h.name)}</span>
                    ${used.has(h.id) ? `<span class="draft-lock-tag">🔒</span>` : ""}
                </button>
            `;
        }).join("");
    }

    function draftSelectHero(heroId) {
        const cur = DRAFT_SEQUENCE[draftState.step];
        if (!cur || draftUsedSet().has(heroId)) return;
        draftState.history.push({ ...cur, heroId });
        if (cur.kind === "ban") {
            if (cur.side === "blue") draftState.blueBans[cur.slot] = heroId;
            else draftState.redBans[cur.slot] = heroId;
        } else {
            if (cur.side === "blue") draftState.bluePicks[cur.slot] = heroId;
            else draftState.redPicks[cur.slot] = heroId;
        }
        draftState.step++;
        renderDraft();
    }

    function draftUndo() {
        const last = draftState.history.pop();
        if (!last) return;
        if (last.kind === "ban") {
            if (last.side === "blue") draftState.blueBans[last.slot] = null;
            else draftState.redBans[last.slot] = null;
        } else {
            if (last.side === "blue") draftState.bluePicks[last.slot] = null;
            else draftState.redPicks[last.slot] = null;
        }
        draftState.step = Math.max(0, draftState.step - 1);
        renderDraft();
    }

    function draftReset() {
        draftState.step = 0;
        draftState.blueBans = [null, null, null];
        draftState.redBans = [null, null, null];
        draftState.bluePicks = [null, null, null, null, null];
        draftState.redPicks = [null, null, null, null, null];
        draftState.history = [];
        renderDraft();
    }

    // -----------------------------------------------------------------------
    // 4) PIZARRA COACH — SOLO MODO NORMAL (Colocar/Mover, Pincel, Borrador, 5v5)
    // -----------------------------------------------------------------------
    const coach = {
        canvas: null,
        ctx: null,
        mapImg: new Image(),
        mapLoaded: false,
        tool: "place", // place | draw | erase
        team: "blue",  // blue | red
        color: "#38BDF8",
        width: 4,
        selectedHero: "lancelot",
        heroQuery: "",
        tokens: [],    // { id, heroId, team, nx, ny }
        strokes: [],   // { color, width, points: [{nx, ny}] }
        undoStack: [],
        draggingToken: null,
        activeStroke: null,
    };

    function getCachedHeroImg(heroId) {
        if (!HERO_IMGS[heroId]) {
            const img = new Image();
            img.onload = () => renderCoachCanvas();
            img.src = heroIconSrc(heroId);
            HERO_IMGS[heroId] = img;
        }
        return HERO_IMGS[heroId];
    }

    function renderCoachHeroPicker() {
        const el = document.getElementById("coachHeroPicker");
        if (!el || !PACK) return;
        const q = coach.heroQuery.trim().toLowerCase();
        const list = PACK.heroes.filter((h) => !q || h.name.toLowerCase().includes(q) || h.id.includes(q)).slice(0, 48);
        el.innerHTML = list.map((h) => `
            <div class="coach-hero-mini ${coach.selectedHero === h.id ? "active" : ""}" data-coach-hero="${esc(h.id)}" title="${esc(h.name)}">
                <img src="${heroIconSrc(h.id)}" alt="${esc(h.name)}" loading="lazy">
            </div>
        `).join("");
    }

    function coachCanvasCoords(ev) {
        const rect = coach.canvas.getBoundingClientRect();
        const nx = (ev.clientX - rect.left) / rect.width;
        const ny = (ev.clientY - rect.top) / rect.height;
        return { nx: Math.max(0.01, Math.min(0.99, nx)), ny: Math.max(0.01, Math.min(0.99, ny)) };
    }

    function findTokenAt(nx, ny) {
        const hitR = 0.035;
        for (let i = coach.tokens.length - 1; i >= 0; i--) {
            const t = coach.tokens[i];
            if (Math.hypot(t.nx - nx, t.ny - ny) <= hitR) return i;
        }
        return -1;
    }

    function renderCoachCanvas() {
        if (!coach.canvas || !coach.ctx) return;
        const c = coach.canvas;
        const ctx = coach.ctx;
        ctx.clearRect(0, 0, c.width, c.height);

        if (coach.mapLoaded) {
            ctx.drawImage(coach.mapImg, 0, 0, c.width, c.height);
        } else {
            ctx.fillStyle = "#0b1424";
            ctx.fillRect(0, 0, c.width, c.height);
        }

        // Strokes
        for (const st of coach.strokes) {
            if (!st.points || st.points.length < 2) continue;
            ctx.save();
            ctx.strokeStyle = st.color;
            ctx.lineWidth = st.width * 1.4;
            ctx.lineCap = "round";
            ctx.lineJoin = "round";
            ctx.beginPath();
            ctx.moveTo(st.points[0].nx * c.width, st.points[0].ny * c.height);
            for (let i = 1; i < st.points.length; i++) {
                ctx.lineTo(st.points[i].nx * c.width, st.points[i].ny * c.height);
            }
            ctx.stroke();
            ctx.restore();
        }

        // Hero tokens
        const r = Math.max(16, Math.round(c.width * 0.023));
        for (const tok of coach.tokens) {
            const cx = tok.nx * c.width;
            const cy = tok.ny * c.height;
            const ringCol = tok.team === "blue" ? "#38BDF8" : "#FB7185";
            const img = getCachedHeroImg(tok.heroId);

            ctx.save();
            ctx.beginPath();
            ctx.arc(cx, cy, r + 3, 0, Math.PI * 2);
            ctx.fillStyle = ringCol;
            ctx.shadowColor = "rgba(0,0,0,0.65)";
            ctx.shadowBlur = 8;
            ctx.fill();

            ctx.beginPath();
            ctx.arc(cx, cy, r, 0, Math.PI * 2);
            ctx.clip();
            if (img.complete && img.naturalWidth > 0) {
                ctx.drawImage(img, cx - r, cy - r, r * 2, r * 2);
            } else {
                ctx.fillStyle = "#1e293b";
                ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
            }
            ctx.restore();
        }
    }

    function coachSaveSnapshot() {
        coach.undoStack.push({
            tokens: coach.tokens.map((t) => ({ ...t })),
            strokes: coach.strokes.map((s) => ({ ...s, points: s.points.map((p) => ({ ...p })) })),
        });
        if (coach.undoStack.length > 30) coach.undoStack.shift();
    }

    function initCoach() {
        const canvas = document.getElementById("coachCanvas");
        if (!canvas) return;
        coach.canvas = canvas;
        coach.ctx = canvas.getContext("2d");

        coach.mapImg.onload = () => {
            coach.mapLoaded = true;
            canvas.width = 1120;
            canvas.height = Math.round(1120 * (coach.mapImg.naturalHeight / coach.mapImg.naturalWidth));
            renderCoachCanvas();
        };
        coach.mapImg.src = "assets/map/coach_map.webp";

        canvas.addEventListener("pointerdown", (ev) => {
            canvas.setPointerCapture(ev.pointerId);
            const { nx, ny } = coachCanvasCoords(ev);
            const hitIdx = findTokenAt(nx, ny);

            if (coach.tool === "erase") {
                if (hitIdx >= 0) {
                    coachSaveSnapshot();
                    coach.tokens.splice(hitIdx, 1);
                    renderCoachCanvas();
                    return;
                }
                // Erase nearest stroke within threshold
                const sIdx = coach.strokes.findIndex((st) =>
                    st.points.some((p) => Math.hypot(p.nx - nx, p.ny - ny) < 0.03)
                );
                if (sIdx >= 0) {
                    coachSaveSnapshot();
                    coach.strokes.splice(sIdx, 1);
                    renderCoachCanvas();
                }
                return;
            }

            if (coach.tool === "place") {
                if (hitIdx >= 0) {
                    coachSaveSnapshot();
                    coach.draggingToken = coach.tokens[hitIdx];
                    return;
                }
                coachSaveSnapshot();
                const tok = {
                    id: Date.now() + Math.random(),
                    heroId: coach.selectedHero,
                    team: coach.team,
                    nx,
                    ny,
                };
                coach.tokens.push(tok);
                coach.draggingToken = tok;
                renderCoachCanvas();
                return;
            }

            if (coach.tool === "draw") {
                coachSaveSnapshot();
                coach.activeStroke = { color: coach.color, width: coach.width, points: [{ nx, ny }] };
                coach.strokes.push(coach.activeStroke);
                renderCoachCanvas();
            }
        });

        canvas.addEventListener("pointermove", (ev) => {
            if (!coach.draggingToken && !coach.activeStroke) return;
            const { nx, ny } = coachCanvasCoords(ev);
            if (coach.draggingToken) {
                coach.draggingToken.nx = nx;
                coach.draggingToken.ny = ny;
                renderCoachCanvas();
            } else if (coach.activeStroke) {
                coach.activeStroke.points.push({ nx, ny });
                renderCoachCanvas();
            }
        });

        const endPointer = () => {
            coach.draggingToken = null;
            coach.activeStroke = null;
        };
        canvas.addEventListener("pointerup", endPointer);
        canvas.addEventListener("pointercancel", endPointer);

        document.getElementById("coachDeploy5v5")?.addEventListener("click", () => {
            coachSaveSnapshot();
            coach.tokens = [
                { id: 1, heroId: "yu_zhong", team: "blue", nx: 0.25, ny: 0.24 },
                { id: 2, heroId: "lancelot", team: "blue", nx: 0.42, ny: 0.62 },
                { id: 3, heroId: "pharsa",   team: "blue", nx: 0.47, ny: 0.52 },
                { id: 4, heroId: "claude",   team: "blue", nx: 0.68, ny: 0.84 },
                { id: 5, heroId: "tigreal",  team: "blue", nx: 0.56, ny: 0.68 },
                { id: 6, heroId: "terizla",  team: "red",  nx: 0.34, ny: 0.17 },
                { id: 7, heroId: "hayabusa", team: "red",  nx: 0.58, ny: 0.38 },
                { id: 8, heroId: "xavier",   team: "red",  nx: 0.54, ny: 0.46 },
                { id: 9, heroId: "beatrix",  team: "red",  nx: 0.78, ny: 0.74 },
                { id: 10, heroId: "khufra",  team: "red",  nx: 0.46, ny: 0.33 },
            ];
            renderCoachCanvas();
        });

        document.getElementById("coachUndoBtn")?.addEventListener("click", () => {
            const snap = coach.undoStack.pop();
            if (!snap) return;
            coach.tokens = snap.tokens;
            coach.strokes = snap.strokes;
            renderCoachCanvas();
        });

        document.getElementById("coachClearBtn")?.addEventListener("click", () => {
            coachSaveSnapshot();
            coach.tokens = [];
            coach.strokes = [];
            renderCoachCanvas();
        });
    }

    // -----------------------------------------------------------------------
    // EVENT DELEGATION & BOOTSTRAP
    // -----------------------------------------------------------------------
    function wireEvents() {
        document.addEventListener("click", (ev) => {
            const heroTrigger = ev.target.closest("[data-hero-open]");
            if (heroTrigger) {
                openHeroModal(heroTrigger.getAttribute("data-hero-open"));
                return;
            }
            const draftHero = ev.target.closest("[data-draft-hero]");
            if (draftHero && !draftHero.disabled) {
                draftSelectHero(draftHero.getAttribute("data-draft-hero"));
                return;
            }
            const coachHero = ev.target.closest("[data-coach-hero]");
            if (coachHero) {
                coach.selectedHero = coachHero.getAttribute("data-coach-hero");
                coach.tool = "place";
                document.querySelectorAll("[data-coach-tool]").forEach((b) =>
                    b.classList.toggle("active", b.getAttribute("data-coach-tool") === "place")
                );
                renderCoachHeroPicker();
                return;
            }
        });

        // Meta change filter pills
        document.querySelectorAll("[data-meta-filter]").forEach((btn) => {
            btn.addEventListener("click", () => {
                metaChangeFilter = btn.getAttribute("data-meta-filter");
                document.querySelectorAll("[data-meta-filter]").forEach((b) => b.classList.toggle("active", b === btn));
                renderMetaChanges();
            });
        });

        // Roster filters
        document.getElementById("rosterSearch")?.addEventListener("input", (e) => {
            rosterQuery = e.target.value;
            renderRoster();
        });
        document.querySelectorAll("[data-roster-role]").forEach((btn) => {
            btn.addEventListener("click", () => {
                rosterRole = btn.getAttribute("data-roster-role");
                document.querySelectorAll("[data-roster-role]").forEach((b) => b.classList.toggle("active", b === btn));
                renderRoster();
            });
        });
        document.querySelectorAll("[data-roster-tier]").forEach((btn) => {
            btn.addEventListener("click", () => {
                rosterTier = btn.getAttribute("data-roster-tier");
                document.querySelectorAll("[data-roster-tier]").forEach((b) => b.classList.toggle("active", b === btn));
                renderRoster();
            });
        });

        // Draft filters & buttons
        document.getElementById("draftSearch")?.addEventListener("input", (e) => {
            draftState.query = e.target.value;
            renderDraft();
        });
        document.querySelectorAll("[data-draft-role]").forEach((btn) => {
            btn.addEventListener("click", () => {
                draftState.roleFilter = btn.getAttribute("data-draft-role");
                document.querySelectorAll("[data-draft-role]").forEach((b) => b.classList.toggle("active", b === btn));
                renderDraft();
            });
        });
        document.getElementById("draftUndoBtn")?.addEventListener("click", draftUndo);
        document.getElementById("draftResetBtn")?.addEventListener("click", draftReset);

        // Coach controls
        document.querySelectorAll("[data-coach-team]").forEach((btn) => {
            btn.addEventListener("click", () => {
                coach.team = btn.getAttribute("data-coach-team");
                document.querySelectorAll("[data-coach-team]").forEach((b) => b.classList.toggle("active", b === btn));
            });
        });
        document.querySelectorAll("[data-coach-tool]").forEach((btn) => {
            btn.addEventListener("click", () => {
                coach.tool = btn.getAttribute("data-coach-tool");
                document.querySelectorAll("[data-coach-tool]").forEach((b) => b.classList.toggle("active", b === btn));
            });
        });
        document.querySelectorAll("[data-coach-color]").forEach((btn) => {
            btn.addEventListener("click", () => {
                coach.color = btn.getAttribute("data-coach-color");
                document.querySelectorAll("[data-coach-color]").forEach((b) => b.classList.toggle("active", b === btn));
            });
        });
        document.getElementById("coachHeroSearch")?.addEventListener("input", (e) => {
            coach.heroQuery = e.target.value;
            renderCoachHeroPicker();
        });

        // Close hero modal on backdrop click
        document.getElementById("heroModalBackdrop")?.addEventListener("click", (e) => {
            if (e.target.id === "heroModalBackdrop") e.target.classList.remove("open");
        });
    }

    function renderDailyDrafts(payload) {
        const strip = document.getElementById("dailyDraftsStrip");
        const grid = document.getElementById("dailyDraftsGrid");
        if (!strip || !grid || !payload || !Array.isArray(payload.drafts) || !payload.drafts.length) return;
        grid.innerHTML = payload.drafts.slice(0, 3).map((d) => {
            const picks = (d.picks || []).map(([role, hid]) => {
                const h = HERO_BY_ID[hid];
                const nm = h ? h.name : hid;
                return `<span class="dd-pick" data-hero-open="${esc(hid)}" title="${esc(ROLE_LABELS[role] || role)} · ${esc(nm)}">
                    <img src="${heroIconSrc(hid)}" ${heroIconFallbackAttr(hid)} alt="${esc(nm)}" loading="lazy">
                </span>`;
            }).join("");
            return `<div class="dd-card">
                <div class="dd-title">${esc(d.title)}</div>
                <div class="dd-summary">${esc(d.summary)}</div>
                <div class="dd-picks">${picks}</div>
            </div>`;
        }).join("");
        strip.hidden = false;
    }

    function renderNews(payload) {
        const strip = document.getElementById("newsStrip");
        const grid = document.getElementById("newsGrid");
        if (!strip || !grid || !payload || !Array.isArray(payload.items) || !payload.items.length) return;
        grid.innerHTML = payload.items.slice(0, 4).map((item) => {
            const tag = String(item.tag || "noticia").toLowerCase();
            const safeUrl = typeof item.url === "string" && /^https?:\/\//.test(item.url) ? item.url : "";
            const wrapOpen = safeUrl
                ? `<a class="news-card" href="${esc(safeUrl)}" target="_blank" rel="noopener noreferrer">`
                : `<div class="news-card">`;
            const wrapClose = safeUrl ? `</a>` : `</div>`;
            return `${wrapOpen}
                <div class="news-card-top">
                    <span class="news-tag nt-${esc(tag)}">${esc(tag)}</span>
                    <span class="news-date">${esc(item.date || "")}</span>
                </div>
                <div class="news-title">${esc(item.title || "")}</div>
                <div class="news-summary">${esc(item.summary || "")}</div>
            ${wrapClose}`;
        }).join("");
        strip.hidden = false;
    }

    async function loadLiveR2Feeds() {
        try {
            const newsResp = await fetch(`${CDN_BASE}/data/news.json`, { cache: "no-cache" });
            if (newsResp.ok) {
                renderNews(await newsResp.json());
            } else {
                const localNews = await fetch("data/news.json", { cache: "no-cache" });
                if (localNews.ok) renderNews(await localNews.json());
            }
        } catch (_err) {
            try {
                const localNews = await fetch("data/news.json", { cache: "no-cache" });
                if (localNews.ok) renderNews(await localNews.json());
            } catch (_e2) {
                // Sin noticias disponibles
            }
        }
        try {
            const balResp = await fetch(`${CDN_BASE}/data/hero_balances.json`, { cache: "no-cache" });
            if (balResp.ok) {
                const bal = await balResp.json();
                if (bal && typeof bal === "object" && PACK && PACK.meta) {
                    if (bal.patch) PACK.meta.patch = bal.patch;
                    if (bal.season) PACK.meta.season = bal.season;
                    if (bal.updated) PACK.meta.updated = bal.updated;
                    if (bal.headline) PACK.meta.headline = bal.headline;
                    if (Array.isArray(bal.bans) && bal.bans.length) PACK.meta.bans = bal.bans;
                    if (Array.isArray(bal.roles) && bal.roles.length) PACK.meta.roles = bal.roles;
                    if (Array.isArray(bal.hero_changes) && bal.hero_changes.length) PACK.meta.hero_changes = bal.hero_changes;
                    renderMeta();
                    const patchBadge = document.getElementById("heroPatchBadge");
                    if (patchBadge && bal.patch) {
                        patchBadge.textContent = `${bal.season || "MLBB"} · Parche ${bal.patch} · App v0.1.54`;
                    }
                }
            }
        } catch (_err) {
            // Fallback silencioso a data/web_pack.json
        }
        try {
            const draftResp = await fetch(`${CDN_BASE}/data/daily_drafts.json`, { cache: "no-cache" });
            if (draftResp.ok) {
                const drafts = await draftResp.json();
                renderDailyDrafts(drafts);
            }
        } catch (_err) {
            // Si falla la red, la tira permanece oculta
        }
    }

    async function boot() {
        initTabs();
        wireEvents();
        initCoach();
        try {
            const resp = await fetch("data/web_pack.json", { cache: "no-cache" });
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            PACK = await resp.json();
            HERO_BY_ID = {};
            (PACK.heroes || []).forEach((h) => { HERO_BY_ID[h.id] = h; });
            const heroCountEl = document.getElementById("heroHeroCount");
            if (heroCountEl && PACK.heroes && PACK.heroes.length) {
                heroCountEl.textContent = `${PACK.heroes.length}+`;
            }
            renderMeta();
            renderRoster();
            renderDraft();
            renderCoachHeroPicker();
            loadLiveR2Feeds();
        } catch (err) {
            console.error("Error cargando web_pack.json:", err);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot);
    } else {
        boot();
    }
})();
