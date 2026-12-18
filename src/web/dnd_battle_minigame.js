(function (global) {
    "use strict";

    const FALLBACK_HEROES = [
        {
            name: "Garret Ironheart",
            characterClass: "Paladin",
            race: "Human",
            level: 3,
            maxHp: 32,
            ac: 16,
            atkBonus: 5,
            dmgBonus: 3,
            imageUrl: ""
        },
        {
            name: "Lyra Moonwhisper",
            characterClass: "Wizard",
            race: "High Elf",
            level: 3,
            maxHp: 24,
            ac: 13,
            atkBonus: 6,
            dmgBonus: 3,
            imageUrl: ""
        }
    ];

    const FALLBACK_MONSTERS = [
        { name: "Goblin Raider", maxHp: 18, ac: 13, atkBonus: 4, dmgDie: 6, dmgBonus: 2, cr: "1/2", imageUrl: "" },
        { name: "Skeleton Knight", maxHp: 26, ac: 14, atkBonus: 4, dmgDie: 8, dmgBonus: 2, cr: "1", imageUrl: "" },
        { name: "Dire Shadow Wolf", maxHp: 32, ac: 14, atkBonus: 5, dmgDie: 8, dmgBonus: 3, cr: "2", imageUrl: "" },
        { name: "Crypt Owlbear", maxHp: 42, ac: 14, atkBonus: 6, dmgDie: 10, dmgBonus: 3, cr: "3", imageUrl: "" },
        { name: "Red Dragon Wyrmling", maxHp: 56, ac: 16, atkBonus: 6, dmgDie: 10, dmgBonus: 4, cr: "4", imageUrl: "" }
    ];

    function parseIntSafe(val, fallback) {
        if (typeof val === "number" && Number.isFinite(val)) {
            return Math.round(val);
        }
        const match = String(val || "").match(/-?\d+/);
        return match ? parseInt(match[0], 10) : fallback;
    }

    function rollDie(sides) {
        return Math.floor(Math.random() * sides) + 1;
    }

    function rollDice(count, sides) {
        let total = 0;
        const rolls = [];
        for (let i = 0; i < count; i += 1) {
            const r = rollDie(sides);
            rolls.push(r);
            total += r;
        }
        return { total, rolls };
    }

    function normalizeHeroes(rawHeroes) {
        if (!Array.isArray(rawHeroes) || rawHeroes.length === 0) {
            return FALLBACK_HEROES.map((h) => Object.assign({}, h));
        }
        return rawHeroes.map(function (pc, idx) {
            const stats = (pc && pc.stats) || {};
            const strMod = Math.floor((parseIntSafe(stats.Str, 14) - 10) / 2);
            const dexMod = Math.floor((parseIntSafe(stats.Dex, 12) - 10) / 2);
            const intMod = Math.floor((parseIntSafe(stats.Int, 12) - 10) / 2);
            const bestMod = Math.max(2, strMod, dexMod, intMod);
            const pb = Math.max(2, parseIntSafe(stats.PB, 2));
            const maxHp = Math.max(22, parseIntSafe(stats.HP, 26));
            const ac = Math.max(12, Math.min(20, parseIntSafe(stats.AC, 15)));
            return {
                name: String((pc && pc.name) || `Hero ${idx + 1}`),
                characterClass: String((pc && pc.characterClass) || "Adventurer"),
                race: String((pc && pc.race) || "Human"),
                level: Math.max(1, parseIntSafe(pc && pc.level, 2)),
                maxHp: maxHp,
                ac: ac,
                atkBonus: bestMod + pb,
                dmgBonus: bestMod,
                imageUrl: String((pc && pc.image && pc.image.url) || (pc && pc.imageUrl) || "")
            };
        });
    }

    function normalizeMonsters(rawMonsters) {
        const list = [];
        if (Array.isArray(rawMonsters)) {
            rawMonsters.forEach(function (m, idx) {
                if (!m || typeof m !== "object") {
                    return;
                }
                const stats = m.stats || {};
                const hp = Math.max(16, Math.min(90, parseIntSafe(stats.HP, 24)));
                const ac = Math.max(11, Math.min(18, parseIntSafe(stats.AC, 13)));
                list.push({
                    name: String(m.name || `Foe ${idx + 1}`),
                    maxHp: hp,
                    ac: ac,
                    atkBonus: Math.max(3, Math.min(8, Math.floor((ac - 10) / 2) + 3)),
                    dmgDie: hp >= 40 ? 10 : hp >= 25 ? 8 : 6,
                    dmgBonus: hp >= 35 ? 3 : 2,
                    cr: String(stats.CR || "1"),
                    imageUrl: String((m.image && m.image.url) || m.imageUrl || "")
                });
            });
        }
        return list.length > 0 ? list : FALLBACK_MONSTERS.map((m) => Object.assign({}, m));
    }

    class DnDBattleMiniGame {
        constructor(options) {
            this.canvas = options.canvas;
            this.ctx = this.canvas ? this.canvas.getContext("2d") : null;
            this.heroes = normalizeHeroes(options.heroes);
            this.monsterPool = normalizeMonsters(options.monsters);
            this.onStateChange = typeof options.onStateChange === "function" ? options.onStateChange : null;

            this.heroIndex = 0;
            this.wave = 1;
            this.monstersSlain = 0;
            this.totalDamageDealt = 0;
            this.critCount = 0;
            this.turnLocked = false;
            this.battleOutcome = "ongoing"; // "ongoing" | "victory" | "defeat"
            this.logLines = [];

            // Visual animation state
            this.imageCache = new Map();
            this.floatingTexts = [];
            this.particles = [];
            this.projectiles = [];
            this.heroAnim = { offsetX: 0, flash: 0, flashColor: "#ffffff" };
            this.monsterAnim = { offsetX: 0, flash: 0, flashColor: "#ffffff" };
            this.shakeFrames = 0;
            this.rafId = null;
            this.startTime = performance.now();

            this._initHeroAndWave(true);
            this._startRenderLoop();
        }

        _loadImage(url) {
            if (!url) {
                return null;
            }
            if (this.imageCache.has(url)) {
                return this.imageCache.get(url);
            }
            const entry = { img: new Image(), loaded: false, failed: false };
            entry.img.onload = function () {
                entry.loaded = true;
            };
            entry.img.onerror = function () {
                entry.failed = true;
            };
            entry.img.src = url;
            this.imageCache.set(url, entry);
            return entry;
        }

        _initHeroAndWave(resetHero) {
            const templateHero = this.heroes[this.heroIndex] || this.heroes[0];
            if (resetHero || !this.hero) {
                this.hero = {
                    name: templateHero.name,
                    characterClass: templateHero.characterClass,
                    race: templateHero.race,
                    level: templateHero.level,
                    hp: templateHero.maxHp,
                    maxHp: templateHero.maxHp,
                    ac: templateHero.ac,
                    atkBonus: templateHero.atkBonus,
                    dmgBonus: templateHero.dmgBonus,
                    spellSlots: 3,
                    maxSpellSlots: 3,
                    potions: 2,
                    charge: 0,
                    guarding: false,
                    imageUrl: templateHero.imageUrl
                };
            } else {
                this.hero.guarding = false;
                this.hero.spellSlots = Math.min(this.hero.maxSpellSlots, this.hero.spellSlots + 1);
                this.hero.potions = Math.min(3, this.hero.potions + 1);
                const healRest = Math.max(4, Math.floor(this.hero.maxHp * 0.25));
                this.hero.hp = Math.min(this.hero.maxHp, this.hero.hp + healRest);
            }

            const baseMon = this.monsterPool[(this.wave - 1) % this.monsterPool.length];
            const scaleTier = Math.floor((this.wave - 1) / this.monsterPool.length);
            const scaledHp = Math.round(baseMon.maxHp * (1 + scaleTier * 0.35 + (this.wave - 1) * 0.08));
            this.monster = {
                name: scaleTier > 0 ? `Veteran ${baseMon.name}` : baseMon.name,
                hp: scaledHp,
                maxHp: scaledHp,
                ac: Math.min(19, baseMon.ac + scaleTier),
                atkBonus: baseMon.atkBonus + scaleTier,
                dmgDie: baseMon.dmgDie,
                dmgBonus: baseMon.dmgBonus + scaleTier,
                cr: baseMon.cr,
                imageUrl: baseMon.imageUrl
            };

            if (this.hero.imageUrl) {
                this._loadImage(this.hero.imageUrl);
            }
            if (this.monster.imageUrl) {
                this._loadImage(this.monster.imageUrl);
            }

            this.battleOutcome = "ongoing";
            this.turnLocked = false;
            this._pushLog(`Wave ${this.wave}: ${this.monster.name} (AC ${this.monster.ac}, ${this.monster.maxHp} HP) enters the arena!`);
            this._emitState();
        }

        selectHero(index) {
            if (index < 0 || index >= this.heroes.length) {
                return;
            }
            this.heroIndex = index;
            this.wave = 1;
            this._initHeroAndWave(true);
        }

        nextWave() {
            if (this.battleOutcome !== "victory") {
                return;
            }
            this.wave += 1;
            this._initHeroAndWave(false);
        }

        reviveHero() {
            this.wave = 1;
            this._initHeroAndWave(true);
        }

        _pushLog(text) {
            this.logLines.unshift(text);
            if (this.logLines.length > 5) {
                this.logLines.length = 5;
            }
        }

        _spawnFloatingText(x, y, text, color, scale) {
            this.floatingTexts.push({
                x: x,
                y: y,
                text: text,
                color: color || "#fff4d2",
                scale: scale || 1,
                alpha: 1,
                vy: -1.1
            });
        }

        _spawnBurst(x, y, color, count) {
            for (let i = 0; i < count; i += 1) {
                const angle = Math.random() * Math.PI * 2;
                const speed = 1.4 + Math.random() * 3.6;
                this.particles.push({
                    x: x,
                    y: y,
                    vx: Math.cos(angle) * speed,
                    vy: Math.sin(angle) * speed - 0.5,
                    radius: 2 + Math.random() * 3.5,
                    color: color,
                    alpha: 1,
                    decay: 0.025 + Math.random() * 0.02
                });
            }
        }

        _spawnProjectile(fromX, fromY, toX, toY, color, onHit) {
            this.projectiles.push({
                x: fromX,
                y: fromY,
                fromX: fromX,
                fromY: fromY,
                toX: toX,
                toY: toY,
                t: 0,
                speed: 0.085,
                color: color,
                onHit: onHit
            });
        }

        _arenaCoords() {
            const w = this.canvas ? this.canvas.width : 640;
            const h = this.canvas ? this.canvas.height : 250;
            return {
                w: w,
                h: h,
                heroX: Math.round(w * 0.25),
                heroY: Math.round(h * 0.56),
                monX: Math.round(w * 0.75),
                monY: Math.round(h * 0.56)
            };
        }

        performAction(actionType) {
            if (this.turnLocked || this.battleOutcome !== "ongoing") {
                return;
            }
            const coords = this._arenaCoords();
            this.hero.guarding = false;

            if (actionType === "melee") {
                this.turnLocked = true;
                this.heroAnim.offsetX = 42;
                const d20 = rollDie(20);
                const total = d20 + this.hero.atkBonus;
                const isCrit = d20 === 20;
                const isFumble = d20 === 1;
                const hit = isCrit || (!isFumble && total >= this.monster.ac);

                if (hit) {
                    const diceCount = isCrit ? 2 : 1;
                    const dmgRoll = rollDice(diceCount, 8);
                    const dmg = dmgRoll.total + this.hero.dmgBonus;
                    this._damageMonster(dmg, isCrit, `Melee Strike (d20=${d20}+${this.hero.atkBonus}=${total})`);
                } else {
                    this._spawnFloatingText(coords.monX, coords.monY - 46, isFumble ? "NAT 1 MISS!" : "MISS!", "#cbd5e1", 1.0);
                    this._pushLog(`${this.hero.name} swings (d20=${d20}+${this.hero.atkBonus}=${total} vs AC ${this.monster.ac}) — Miss!`);
                }
                this._finishPlayerTurn();
                return;
            }

            if (actionType === "spell") {
                if (this.hero.spellSlots <= 0) {
                    this._pushLog("No Spell Slots remaining! Clear the wave to recharge.");
                    this._emitState();
                    return;
                }
                this.turnLocked = true;
                this.hero.spellSlots -= 1;
                const d20 = rollDie(20);
                const total = d20 + this.hero.atkBonus + 1;
                const isCrit = d20 === 20;
                const hit = isCrit || total >= this.monster.ac - 1;

                this._spawnProjectile(coords.heroX + 35, coords.heroY - 12, coords.monX - 24, coords.monY - 12, "#ff7b29", () => {
                    if (hit) {
                        const dmgRoll = rollDice(isCrit ? 4 : 2, 6);
                        const dmg = dmgRoll.total + 4;
                        this._damageMonster(dmg, isCrit, `Arcane Blast (d20=${d20}+${this.hero.atkBonus + 1}=${total})`);
                        this._spawnBurst(coords.monX, coords.monY - 10, "#ff9f43", 20);
                    } else {
                        const graze = rollDie(4) + 1;
                        this._damageMonster(graze, false, `Arcane Blast splash (${graze})`);
                        this._spawnBurst(coords.monX, coords.monY - 10, "#f59e0b", 10);
                    }
                    this._finishPlayerTurn();
                });
                this._emitState();
                return;
            }

            if (actionType === "guard") {
                this.turnLocked = true;
                this.hero.guarding = true;
                this.hero.charge = Math.min(100, this.hero.charge + 25);
                this._spawnBurst(coords.heroX, coords.heroY, "#60a5fa", 14);
                this._spawnFloatingText(coords.heroX, coords.heroY - 48, "+4 AC GUARD", "#93c5fd", 1.05);
                this._pushLog(`${this.hero.name} raises a defensive guard (+4 AC & Riposte ready)!`);
                this._finishPlayerTurn();
                return;
            }

            if (actionType === "potion") {
                if (this.hero.potions <= 0) {
                    this._pushLog("No Healing Potions left! Clear the wave to find more.");
                    this._emitState();
                    return;
                }
                this.turnLocked = true;
                this.hero.potions -= 1;
                const heal = rollDice(2, 4).total + 3;
                this.hero.hp = Math.min(this.hero.maxHp, this.hero.hp + heal);
                this._spawnBurst(coords.heroX, coords.heroY, "#34d399", 18);
                this._spawnFloatingText(coords.heroX, coords.heroY - 48, `+${heal} HP`, "#4ade80", 1.15);
                this._pushLog(`${this.hero.name} drinks a Healing Potion and restores ${heal} HP!`);
                this._finishPlayerTurn();
                return;
            }

            if (actionType === "smite") {
                if (this.hero.charge < 100) {
                    this._pushLog(`Heroic Smite needs 100% charge (currently ${this.hero.charge}%).`);
                    this._emitState();
                    return;
                }
                this.turnLocked = true;
                this.hero.charge = 0;
                this.heroAnim.offsetX = 56;
                const dmg = rollDice(3, 8).total + this.hero.dmgBonus + 2;
                this._spawnProjectile(coords.heroX + 30, coords.heroY - 22, coords.monX, coords.monY - 10, "#fde047", () => {
                    this._damageMonster(dmg, true, "HEROIC SMITE");
                    this._spawnBurst(coords.monX, coords.monY - 8, "#facc15", 28);
                    this._finishPlayerTurn();
                });
                this._emitState();
            }
        }

        _damageMonster(dmg, isCrit, label) {
            const coords = this._arenaCoords();
            this.monster.hp = Math.max(0, this.monster.hp - dmg);
            this.totalDamageDealt += dmg;
            this.hero.charge = Math.min(100, this.hero.charge + (isCrit ? 40 : 25));
            this.monsterAnim.flash = 10;
            this.monsterAnim.flashColor = isCrit ? "#facc15" : "#ef4444";
            this.monsterAnim.offsetX = 14;
            if (isCrit) {
                this.critCount += 1;
                this.shakeFrames = 10;
            }
            this._spawnBurst(coords.monX, coords.monY - 12, isCrit ? "#facc15" : "#f87171", isCrit ? 22 : 12);
            this._spawnFloatingText(
                coords.monX,
                coords.monY - 50,
                isCrit ? `CRIT! -${dmg}` : `-${dmg}`,
                isCrit ? "#fde047" : "#fca5a5",
                isCrit ? 1.3 : 1.05
            );
            this._pushLog(`${label} deals ${dmg} damage to ${this.monster.name}!${isCrit ? " CRITICAL HIT!" : ""}`);
        }

        _finishPlayerTurn() {
            this._emitState();
            if (this.monster.hp <= 0) {
                this.monstersSlain += 1;
                this.battleOutcome = "victory";
                this.turnLocked = false;
                this._pushLog(`Victory! ${this.monster.name} is vanquished! Ready for Wave ${this.wave + 1}.`);
                this._emitState();
                return;
            }
            setTimeout(() => this._monsterTurn(), 520);
        }

        _monsterTurn() {
            if (this.battleOutcome !== "ongoing") {
                this.turnLocked = false;
                this._emitState();
                return;
            }
            const coords = this._arenaCoords();
            this.monsterAnim.offsetX = -38;
            const effectiveAc = this.hero.ac + (this.hero.guarding ? 4 : 0);
            const d20 = rollDie(20);
            const total = d20 + this.monster.atkBonus;
            const isCrit = d20 === 20;
            const hit = isCrit || (d20 !== 1 && total >= effectiveAc);

            if (hit) {
                const dmg = rollDice(isCrit ? 2 : 1, this.monster.dmgDie).total + this.monster.dmgBonus;
                this.hero.hp = Math.max(0, this.hero.hp - dmg);
                this.hero.charge = Math.min(100, this.hero.charge + 15);
                this.heroAnim.flash = 10;
                this.heroAnim.flashColor = "#ef4444";
                this.heroAnim.offsetX = -14;
                if (isCrit) {
                    this.shakeFrames = 8;
                }
                this._spawnBurst(coords.heroX, coords.heroY - 8, "#ef4444", 12);
                this._spawnFloatingText(
                    coords.heroX,
                    coords.heroY - 48,
                    isCrit ? `CRIT -${dmg}` : `-${dmg}`,
                    "#f87171",
                    isCrit ? 1.2 : 1.0
                );
                this._pushLog(`${this.monster.name} strikes (d20=${d20}+${this.monster.atkBonus}=${total} vs AC ${effectiveAc}) for ${dmg} dmg!`);
            } else {
                this._spawnFloatingText(coords.heroX, coords.heroY - 48, this.hero.guarding ? "BLOCKED!" : "DODGED!", "#93c5fd", 1.05);
                this._pushLog(`${this.monster.name} attacks (${total} vs AC ${effectiveAc}) — Blocked!`);
                if (this.hero.guarding) {
                    const riposteDmg = rollDie(6) + this.hero.dmgBonus;
                    this._damageMonster(riposteDmg, false, `${this.hero.name}'s Riposte`);
                    if (this.monster.hp <= 0) {
                        this.monstersSlain += 1;
                        this.battleOutcome = "victory";
                        this.turnLocked = false;
                        this._pushLog(`Riposte Victory! ${this.monster.name} falls!`);
                        this._emitState();
                        return;
                    }
                }
            }

            if (this.hero.hp <= 0) {
                this.battleOutcome = "defeat";
                this._pushLog(`${this.hero.name} falls in Wave ${this.wave}! Revive to jump right back in.`);
            }
            this.turnLocked = false;
            this._emitState();
        }

        getState() {
            return {
                heroes: this.heroes,
                heroIndex: this.heroIndex,
                hero: Object.assign({}, this.hero),
                monster: Object.assign({}, this.monster),
                wave: this.wave,
                monstersSlain: this.monstersSlain,
                totalDamageDealt: this.totalDamageDealt,
                critCount: this.critCount,
                turnLocked: this.turnLocked,
                battleOutcome: this.battleOutcome,
                logLines: this.logLines.slice()
            };
        }

        _emitState() {
            if (this.onStateChange) {
                this.onStateChange(this.getState());
            }
        }

        _startRenderLoop() {
            if (!this.ctx) {
                return;
            }
            const tick = (now) => {
                this._drawFrame(now);
                this.rafId = global.requestAnimationFrame(tick);
            };
            this.rafId = global.requestAnimationFrame(tick);
        }

        destroy() {
            if (this.rafId) {
                global.cancelAnimationFrame(this.rafId);
                this.rafId = null;
            }
        }

        _drawFrame(now) {
            const ctx = this.ctx;
            if (!ctx || !this.canvas) {
                return;
            }
            const t = (now - this.startTime) / 1000;
            const coords = this._arenaCoords();
            const w = coords.w;
            const h = coords.h;

            // Ease attack offsets back to 0
            this.heroAnim.offsetX *= 0.82;
            this.monsterAnim.offsetX *= 0.82;
            if (this.heroAnim.flash > 0) this.heroAnim.flash -= 1;
            if (this.monsterAnim.flash > 0) this.monsterAnim.flash -= 1;

            ctx.save();
            if (this.shakeFrames > 0) {
                this.shakeFrames -= 1;
                const mag = 4;
                ctx.translate((Math.random() - 0.5) * mag * 2, (Math.random() - 0.5) * mag * 2);
            }

            // Dungeon arena background gradient
            const bg = ctx.createLinearGradient(0, 0, 0, h);
            bg.addColorStop(0, "#1c120d");
            bg.addColorStop(0.62, "#2b1b12");
            bg.addColorStop(1, "#18100b");
            ctx.fillStyle = bg;
            ctx.fillRect(0, 0, w, h);

            // Flickering wall torches
            const flicker = 0.85 + Math.sin(t * 11) * 0.12 + Math.cos(t * 7.3) * 0.06;
            [w * 0.14, w * 0.5, w * 0.86].forEach(function (tx) {
                const rad = ctx.createRadialGradient(tx, 42, 4, tx, 42, 72 * flicker);
                rad.addColorStop(0, "rgba(255, 190, 92, 0.36)");
                rad.addColorStop(0.5, "rgba(217, 94, 30, 0.12)");
                rad.addColorStop(1, "rgba(0, 0, 0, 0)");
                ctx.fillStyle = rad;
                ctx.beginPath();
                ctx.arc(tx, 42, 72 * flicker, 0, Math.PI * 2);
                ctx.fill();

                ctx.fillStyle = "#f59e0b";
                ctx.beginPath();
                ctx.arc(tx, 42, 4.5 * flicker, 0, Math.PI * 2);
                ctx.fill();
            });

            // Arena stone floor & arcane rune ring
            ctx.fillStyle = "#221710";
            ctx.fillRect(0, h * 0.72, w, h * 0.28);
            ctx.strokeStyle = "rgba(197, 160, 89, 0.28)";
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.ellipse(w * 0.5, h * 0.76, w * 0.36, 20, 0, 0, Math.PI * 2);
            ctx.stroke();

            // Draw Hero & Monster tokens
            const heroBob = Math.sin(t * 2.8) * 3;
            const monBob = Math.sin(t * 3.1 + 1.4) * 3;
            const hx = coords.heroX + this.heroAnim.offsetX;
            const hy = coords.heroY + heroBob;
            const mx = coords.monX + this.monsterAnim.offsetX;
            const my = coords.monY + monBob;

            this._drawCombatant(ctx, hx, hy, this.hero, "#2e6b3e", "#c5a059", this.heroAnim, true);
            this._drawCombatant(ctx, mx, my, this.monster, "#8b0000", "#f59e0b", this.monsterAnim, false);

            // Guard shield aura
            if (this.hero && this.hero.guarding) {
                ctx.strokeStyle = "rgba(96, 165, 250, 0.85)";
                ctx.lineWidth = 3;
                ctx.beginPath();
                ctx.arc(hx, hy, 44 + Math.sin(t * 6) * 2, 0, Math.PI * 2);
                ctx.stroke();
            }

            // Update & draw projectiles
            for (let i = this.projectiles.length - 1; i >= 0; i -= 1) {
                const p = this.projectiles[i];
                p.t += p.speed;
                p.x = p.fromX + (p.toX - p.fromX) * p.t;
                p.y = p.fromY + (p.toY - p.fromY) * p.t - Math.sin(p.t * Math.PI) * 24;

                const glow = ctx.createRadialGradient(p.x, p.y, 2, p.x, p.y, 18);
                glow.addColorStop(0, "#ffffff");
                glow.addColorStop(0.4, p.color);
                glow.addColorStop(1, "rgba(0,0,0,0)");
                ctx.fillStyle = glow;
                ctx.beginPath();
                ctx.arc(p.x, p.y, 18, 0, Math.PI * 2);
                ctx.fill();

                if (p.t >= 1) {
                    const cb = p.onHit;
                    this.projectiles.splice(i, 1);
                    if (typeof cb === "function") {
                        cb();
                    }
                }
            }

            // Update & draw particles
            for (let i = this.particles.length - 1; i >= 0; i -= 1) {
                const pt = this.particles[i];
                pt.x += pt.vx;
                pt.y += pt.vy;
                pt.vy += 0.08;
                pt.alpha -= pt.decay;
                if (pt.alpha <= 0) {
                    this.particles.splice(i, 1);
                    continue;
                }
                ctx.globalAlpha = Math.max(0, pt.alpha);
                ctx.fillStyle = pt.color;
                ctx.beginPath();
                ctx.arc(pt.x, pt.y, pt.radius, 0, Math.PI * 2);
                ctx.fill();
            }
            ctx.globalAlpha = 1;

            // Floating damage / heal popups
            for (let i = this.floatingTexts.length - 1; i >= 0; i -= 1) {
                const ft = this.floatingTexts[i];
                ft.y += ft.vy;
                ft.alpha -= 0.018;
                if (ft.alpha <= 0) {
                    this.floatingTexts.splice(i, 1);
                    continue;
                }
                ctx.save();
                ctx.globalAlpha = Math.max(0, ft.alpha);
                ctx.font = `bold ${Math.round(16 * ft.scale)}px Georgia, serif`;
                ctx.textAlign = "center";
                ctx.strokeStyle = "#140b06";
                ctx.lineWidth = 3.5;
                ctx.strokeText(ft.text, ft.x, ft.y);
                ctx.fillStyle = ft.color;
                ctx.fillText(ft.text, ft.x, ft.y);
                ctx.restore();
            }

            ctx.restore();
        }

        _drawCombatant(ctx, x, y, entity, fillColor, rimColor, anim, isHero) {
            if (!entity) {
                return;
            }
            const radius = 34;

            // Ground shadow
            ctx.fillStyle = "rgba(0, 0, 0, 0.45)";
            ctx.beginPath();
            ctx.ellipse(x, y + radius + 10, 32, 8, 0, 0, Math.PI * 2);
            ctx.fill();

            // Token medallion
            ctx.save();
            ctx.beginPath();
            ctx.arc(x, y, radius, 0, Math.PI * 2);
            ctx.closePath();
            ctx.fillStyle = anim.flash > 0 ? anim.flashColor : fillColor;
            ctx.fill();

            const cached = entity.imageUrl ? this.imageCache.get(entity.imageUrl) : null;
            if (cached && cached.loaded && !cached.failed && anim.flash === 0) {
                ctx.save();
                ctx.clip();
                ctx.drawImage(cached.img, x - radius, y - radius, radius * 2, radius * 2);
                ctx.restore();
            } else {
                ctx.fillStyle = "#fdf6e3";
                ctx.font = "bold 24px Georgia, serif";
                ctx.textAlign = "center";
                ctx.textBaseline = "middle";
                ctx.fillText(isHero ? "⚔" : "🐉", x, y + 1);
            }

            ctx.lineWidth = 3;
            ctx.strokeStyle = rimColor;
            ctx.beginPath();
            ctx.arc(x, y, radius, 0, Math.PI * 2);
            ctx.stroke();
            ctx.restore();

            // Name + HP Bar above combatant
            const barW = 128;
            const barH = 10;
            const bx = x - barW / 2;
            const by = y - radius - 26;
            const pct = Math.max(0, Math.min(1, entity.hp / Math.max(1, entity.maxHp)));

            ctx.fillStyle = "#f6e7c1";
            ctx.font = "bold 12px Georgia, serif";
            ctx.textAlign = "center";
            ctx.fillText(entity.name.slice(0, 22), x, by - 6);

            ctx.fillStyle = "#160e0a";
            ctx.fillRect(bx, by, barW, barH);
            ctx.fillStyle = isHero ? (pct > 0.35 ? "#22c55e" : "#ef4444") : "#dc2626";
            ctx.fillRect(bx + 1, by + 1, Math.round((barW - 2) * pct), barH - 2);
            ctx.strokeStyle = "#c5a059";
            ctx.lineWidth = 1;
            ctx.strokeRect(bx, by, barW, barH);

            ctx.fillStyle = "#efe0be";
            ctx.font = "bold 10.5px sans-serif";
            ctx.fillText(`HP ${entity.hp}/${entity.maxHp}  •  AC ${entity.ac}`, x, y + radius + 26);
        }
    }

    global.DnDBattleMiniGame = DnDBattleMiniGame;
})(window);
