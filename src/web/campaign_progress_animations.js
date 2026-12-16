/**
 * Multi-stage D&D campaign generation progress animations.
 * Plays 3 distinct animations for 10 seconds each (cycling if generation takes longer):
 *   1. Realistic 3D Rolling D20 (powered by RealisticD20Roller)
 *   2. Enchanted Cartographer's Realm Map (live parchment map + glowing quest trail)
 *   3. Awakening the Dragon's Forge (counter-rotating arcane rune rings + rising embers)
 */

const STAGE_DURATION_MS = 10000;

function prepareHiDpiCanvas(canvas) {
    const cssWidth = canvas.clientWidth || canvas.width || 300;
    const cssHeight = canvas.clientHeight || canvas.height || 220;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const targetW = Math.round(cssWidth * dpr);
    const targetH = Math.round(cssHeight * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, width: cssWidth, height: cssHeight };
}

/**
 * Scene 2: Enchanted Cartographer's Realm Map
 * Draws mountains, winding river, spinning golden compass rose, and a glowing quest trail.
 */
export class RealmMapAnimator {
    constructor(canvas) {
        this.canvas = canvas;
        this.rafId = null;
        this.running = false;
        this.startTime = 0;

        this.waypoints = [
            { x: 0.16, y: 0.72, name: 'Outpost' },
            { x: 0.36, y: 0.48, name: 'Whisperwood' },
            { x: 0.60, y: 0.58, name: 'Sunken Keep' },
            { x: 0.82, y: 0.28, name: "Dragon's Peak" }
        ];
        this.mountains = [
            { x: 0.24, y: 0.28, s: 18 },
            { x: 0.31, y: 0.24, s: 24 },
            { x: 0.39, y: 0.29, s: 17 },
            { x: 0.72, y: 0.23, s: 22 },
            { x: 0.80, y: 0.19, s: 26 },
            { x: 0.88, y: 0.25, s: 18 },
            { x: 0.67, y: 0.76, s: 16 },
            { x: 0.74, y: 0.73, s: 20 }
        ];
        this.trees = [
            { x: 0.31, y: 0.56 }, { x: 0.35, y: 0.61 }, { x: 0.40, y: 0.54 },
            { x: 0.44, y: 0.46 }, { x: 0.28, y: 0.47 }, { x: 0.47, y: 0.59 }
        ];
    }

    start() {
        if (this.running || !this.canvas) {
            return;
        }
        this.running = true;
        this.startTime = performance.now();
        const tick = (now) => {
            if (!this.running) {
                return;
            }
            this.render(now - this.startTime);
            this.rafId = window.requestAnimationFrame(tick);
        };
        this.rafId = window.requestAnimationFrame(tick);
    }

    stop() {
        this.running = false;
        if (this.rafId !== null) {
            window.cancelAnimationFrame(this.rafId);
            this.rafId = null;
        }
    }

    render(elapsedMs) {
        const { ctx, width: w, height: h } = prepareHiDpiCanvas(this.canvas);
        const progress = Math.min(1, (elapsedMs % STAGE_DURATION_MS) / (STAGE_DURATION_MS * 0.86));
        const pulse = 0.5 + 0.5 * Math.sin(elapsedMs * 0.005);

        ctx.clearRect(0, 0, w, h);

        // Parchment scroll panel
        const pad = 10;
        const rx = pad;
        const ry = pad;
        const rw = w - pad * 2;
        const rh = h - pad * 2;

        const bgGrad = ctx.createRadialGradient(w * 0.5, h * 0.45, 12, w * 0.5, h * 0.5, w * 0.62);
        bgGrad.addColorStop(0, '#fbf3dc');
        bgGrad.addColorStop(0.75, '#efe0ba');
        bgGrad.addColorStop(1, '#dcc491');

        ctx.save();
        ctx.beginPath();
        ctx.roundRect(rx, ry, rw, rh, 10);
        ctx.fillStyle = bgGrad;
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#9d7637';
        ctx.stroke();

        // Inner decorative cartography border
        ctx.beginPath();
        ctx.roundRect(rx + 5, ry + 5, rw - 10, rh - 10, 6);
        ctx.lineWidth = 1;
        ctx.strokeStyle = 'rgba(139, 0, 0, 0.35)';
        ctx.stroke();

        // Faint latitude/longitude grid lines
        ctx.strokeStyle = 'rgba(122, 92, 48, 0.14)';
        ctx.lineWidth = 1;
        for (let gx = rx + 36; gx < rx + rw - 12; gx += 38) {
            ctx.beginPath();
            ctx.moveTo(gx, ry + 6);
            ctx.lineTo(gx, ry + rh - 6);
            ctx.stroke();
        }
        for (let gy = ry + 34; gy < ry + rh - 12; gy += 34) {
            ctx.beginPath();
            ctx.moveTo(rx + 6, gy);
            ctx.lineTo(rx + rw - 6, gy);
            ctx.stroke();
        }

        // Winding river flowing across the realm
        const riverProgress = Math.min(1, progress * 1.45);
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(rx + rw * 0.08, ry + rh * 0.14);
        ctx.bezierCurveTo(
            rx + rw * 0.25,
            ry + rh * 0.36,
            rx + rw * 0.42,
            ry + rh * 0.66,
            rx + rw * 0.54,
            ry + rh * 0.88
        );
        ctx.strokeStyle = 'rgba(54, 104, 148, 0.55)';
        ctx.lineWidth = 5;
        ctx.lineCap = 'round';
        ctx.setLineDash([280 * riverProgress, 320]);
        ctx.stroke();
        ctx.restore();

        // Mountains ink in sequentially
        this.mountains.forEach((m, idx) => {
            const appear = Math.max(0, Math.min(1, progress * 2.2 - idx * 0.12));
            if (appear <= 0) {
                return;
            }
            const mx = rx + m.x * rw;
            const my = ry + m.y * rh;
            const ms = m.s * appear;

            ctx.save();
            ctx.globalAlpha = appear * 0.9;
            ctx.beginPath();
            ctx.moveTo(mx - ms * 0.72, my + ms * 0.45);
            ctx.lineTo(mx, my - ms * 0.65);
            ctx.lineTo(mx + ms * 0.72, my + ms * 0.45);
            ctx.closePath();
            ctx.fillStyle = '#d8c298';
            ctx.fill();
            ctx.strokeStyle = '#6c4d2c';
            ctx.lineWidth = 1.4;
            ctx.stroke();

            // Shaded ridge face
            ctx.beginPath();
            ctx.moveTo(mx, my - ms * 0.65);
            ctx.lineTo(mx + ms * 0.18, my + ms * 0.45);
            ctx.lineTo(mx + ms * 0.72, my + ms * 0.45);
            ctx.closePath();
            ctx.fillStyle = 'rgba(108, 77, 44, 0.24)';
            ctx.fill();
            ctx.restore();
        });

        // Ancient forest cluster
        this.trees.forEach((t, idx) => {
            const appear = Math.max(0, Math.min(1, progress * 2.0 - 0.18 - idx * 0.08));
            if (appear <= 0) {
                return;
            }
            const tx = rx + t.x * rw;
            const ty = ry + t.y * rh;
            ctx.save();
            ctx.globalAlpha = appear * 0.85;
            ctx.fillStyle = '#4e6f41';
            ctx.beginPath();
            ctx.arc(tx, ty, 5.5 * appear, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = '#334d29';
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.restore();
        });

        // Glowing crimson dotted quest trail connecting waypoints
        const pts = this.waypoints.map((wp) => ({
            x: rx + wp.x * rw,
            y: ry + wp.y * rh,
            name: wp.name
        }));
        const segCount = pts.length - 1;
        const scaled = progress * segCount;

        ctx.save();
        ctx.strokeStyle = '#8b0000';
        ctx.lineWidth = 2.4;
        ctx.setLineDash([5, 5]);
        ctx.lineDashOffset = -(elapsedMs * 0.025);
        ctx.beginPath();
        ctx.moveTo(pts[0].x, pts[0].y);
        let tipX = pts[0].x;
        let tipY = pts[0].y;
        for (let i = 0; i < segCount; i += 1) {
            const segT = Math.max(0, Math.min(1, scaled - i));
            if (segT <= 0) {
                break;
            }
            const nx = pts[i].x + (pts[i + 1].x - pts[i].x) * segT;
            const ny = pts[i].y + (pts[i + 1].y - pts[i].y) * segT;
            ctx.lineTo(nx, ny);
            tipX = nx;
            tipY = ny;
        }
        ctx.stroke();
        ctx.restore();

        // Enchanted quill / spark at the tip of the ink trail
        ctx.save();
        const tipGlow = ctx.createRadialGradient(tipX, tipY, 1, tipX, tipY, 13);
        tipGlow.addColorStop(0, 'rgba(255, 224, 128, 0.95)');
        tipGlow.addColorStop(0.5, 'rgba(184, 41, 20, 0.5)');
        tipGlow.addColorStop(1, 'rgba(184, 41, 20, 0)');
        ctx.fillStyle = tipGlow;
        ctx.beginPath();
        ctx.arc(tipX, tipY, 13, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        // Waypoints & labels
        pts.forEach((pt, idx) => {
            const reached = scaled >= idx - 0.05;
            if (!reached) {
                return;
            }
            ctx.save();
            // Outer gold halo
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, 7 + pulse * 2.5, 0, Math.PI * 2);
            ctx.fillStyle = 'rgba(212, 175, 55, 0.28)';
            ctx.fill();

            // Crimson pin
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, 4.5, 0, Math.PI * 2);
            ctx.fillStyle = idx === pts.length - 1 ? '#b82914' : '#8b0000';
            ctx.fill();
            ctx.lineWidth = 1.4;
            ctx.strokeStyle = '#fff5d6';
            ctx.stroke();

            // Landmark label
            ctx.font = '700 10px "Book Antiqua", Georgia, serif';
            ctx.fillStyle = '#4a2c2a';
            ctx.textAlign = 'center';
            ctx.fillText(pt.name, pt.x, pt.y + 18);
            ctx.restore();
        });

        // Rotating ornate golden Compass Rose (bottom-left)
        const cx = rx + rw - 36;
        const cy = ry + rh - 34;
        const angle = elapsedMs * 0.0009;
        ctx.save();
        ctx.translate(cx, cy);
        ctx.beginPath();
        ctx.arc(0, 0, 18, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(139, 0, 0, 0.55)';
        ctx.lineWidth = 1.3;
        ctx.stroke();

        ctx.rotate(angle);
        for (let k = 0; k < 4; k += 1) {
            ctx.rotate(Math.PI / 2);
            ctx.beginPath();
            ctx.moveTo(0, -16);
            ctx.lineTo(3.5, -3.5);
            ctx.lineTo(0, 0);
            ctx.closePath();
            ctx.fillStyle = k === 0 ? '#8b0000' : '#b8944f';
            ctx.fill();

            ctx.beginPath();
            ctx.moveTo(0, -16);
            ctx.lineTo(-3.5, -3.5);
            ctx.lineTo(0, 0);
            ctx.closePath();
            ctx.fillStyle = '#e4c272';
            ctx.fill();
        }
        ctx.beginPath();
        ctx.arc(0, 0, 2.8, 0, Math.PI * 2);
        ctx.fillStyle = '#fff3cf';
        ctx.fill();
        ctx.restore();

        ctx.restore();
    }
}

/**
 * Scene 3: Awakening the Dragon's Forge
 * Counter-rotating golden arcane rings, rising fire embers, and glowing dragon emblem.
 */
export class DragonForgeAnimator {
    constructor(canvas) {
        this.canvas = canvas;
        this.rafId = null;
        this.running = false;
        this.startTime = 0;
        this.embers = Array.from({ length: 34 }, (_, i) => ({
            x: (i * 0.031 + 0.07) % 1,
            y: (i * 0.137) % 1,
            speed: 0.07 + (i % 7) * 0.018,
            size: 1.5 + (i % 4) * 0.85,
            drift: ((i % 5) - 2) * 0.025,
            phase: i * 1.1
        }));
    }

    start() {
        if (this.running || !this.canvas) {
            return;
        }
        this.running = true;
        this.startTime = performance.now();
        const tick = (now) => {
            if (!this.running) {
                return;
            }
            this.render(now - this.startTime);
            this.rafId = window.requestAnimationFrame(tick);
        };
        this.rafId = window.requestAnimationFrame(tick);
    }

    stop() {
        this.running = false;
        if (this.rafId !== null) {
            window.cancelAnimationFrame(this.rafId);
            this.rafId = null;
        }
    }

    render(elapsedMs) {
        const { ctx, width: w, height: h } = prepareHiDpiCanvas(this.canvas);
        const t = elapsedMs * 0.001;
        const cx = w * 0.5;
        const cy = h * 0.5;
        const pulse = 0.5 + 0.5 * Math.sin(t * 3.4);

        ctx.clearRect(0, 0, w, h);

        // Deep forge vignette card
        const pad = 10;
        ctx.save();
        ctx.beginPath();
        ctx.roundRect(pad, pad, w - pad * 2, h - pad * 2, 12);
        const bgGrad = ctx.createRadialGradient(cx, cy, 10, cx, cy, w * 0.58);
        bgGrad.addColorStop(0, '#5a120a');
        bgGrad.addColorStop(0.52, '#2d0b09');
        bgGrad.addColorStop(1, '#140605');
        ctx.fillStyle = bgGrad;
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#c5a059';
        ctx.stroke();
        ctx.clip();

        // Ambient fire radiance
        const fireGlow = ctx.createRadialGradient(cx, cy, 6, cx, cy, 78 + pulse * 14);
        fireGlow.addColorStop(0, 'rgba(255, 196, 84, 0.48)');
        fireGlow.addColorStop(0.45, 'rgba(216, 56, 20, 0.25)');
        fireGlow.addColorStop(1, 'rgba(216, 56, 20, 0)');
        ctx.fillStyle = fireGlow;
        ctx.beginPath();
        ctx.arc(cx, cy, 92, 0, Math.PI * 2);
        ctx.fill();

        // Outer rotating arcane rune ring
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(t * 0.45);
        ctx.beginPath();
        ctx.arc(0, 0, 74, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(212, 175, 55, 0.78)';
        ctx.lineWidth = 1.8;
        ctx.setLineDash([8, 6]);
        ctx.stroke();

        // 12 arcane rune ticks around outer circle
        const glyphs = ['✦', '❖', '✧', '⬡', '✦', '❖', '✧', '⬡', '✦', '❖', '✧', '⬡'];
        ctx.font = '700 10px Georgia, serif';
        ctx.fillStyle = '#f3d485';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        glyphs.forEach((glyph, idx) => {
            const a = (idx / glyphs.length) * Math.PI * 2;
            ctx.fillText(glyph, Math.cos(a) * 63, Math.sin(a) * 63);
        });
        ctx.restore();

        // Inner counter-rotating hexagonal sigil
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(-t * 0.72);
        ctx.beginPath();
        for (let i = 0; i < 6; i += 1) {
            const a = (i / 6) * Math.PI * 2;
            const px = Math.cos(a) * 46;
            const py = Math.sin(a) * 46;
            if (i === 0) {
                ctx.moveTo(px, py);
            } else {
                ctx.lineTo(px, py);
            }
        }
        ctx.closePath();
        ctx.strokeStyle = 'rgba(255, 166, 64, 0.75)';
        ctx.lineWidth = 1.6;
        ctx.stroke();

        // Second offset triangle forming arcane star
        ctx.beginPath();
        for (let i = 0; i < 3; i += 1) {
            const a = (i / 3) * Math.PI * 2 - Math.PI / 2;
            const px = Math.cos(a) * 44;
            const py = Math.sin(a) * 44;
            if (i === 0) {
                ctx.moveTo(px, py);
            } else {
                ctx.lineTo(px, py);
            }
        }
        ctx.closePath();
        ctx.strokeStyle = 'rgba(255, 224, 130, 0.55)';
        ctx.lineWidth = 1.2;
        ctx.stroke();
        ctx.restore();

        // Central glowing dragon crest / forge eye
        ctx.save();
        ctx.translate(cx, cy);
        const eyeScale = 1 + pulse * 0.08;
        ctx.scale(eyeScale, eyeScale);

        // Shield medallion
        ctx.beginPath();
        ctx.moveTo(0, -26);
        ctx.lineTo(22, -12);
        ctx.lineTo(18, 14);
        ctx.lineTo(0, 27);
        ctx.lineTo(-18, 14);
        ctx.lineTo(-22, -12);
        ctx.closePath();
        const crestGrad = ctx.createLinearGradient(0, -26, 0, 27);
        crestGrad.addColorStop(0, '#c22312');
        crestGrad.addColorStop(0.55, '#7c0a02');
        crestGrad.addColorStop(1, '#3b0402');
        ctx.fillStyle = crestGrad;
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#f3d485';
        ctx.stroke();

        // Glowing dragon eye inside medallion
        ctx.beginPath();
        ctx.moveTo(-14, 0);
        ctx.quadraticCurveTo(0, -11, 14, 0);
        ctx.quadraticCurveTo(0, 11, -14, 0);
        ctx.closePath();
        const irisGrad = ctx.createRadialGradient(0, 0, 1, 0, 0, 14);
        irisGrad.addColorStop(0, '#fff9c4');
        irisGrad.addColorStop(0.55, '#ff9800');
        irisGrad.addColorStop(1, '#d84315');
        ctx.fillStyle = irisGrad;
        ctx.fill();

        // Vertical dragon slit pupil
        ctx.beginPath();
        ctx.ellipse(0, 0, 2.2, 7.2, 0, 0, Math.PI * 2);
        ctx.fillStyle = '#1b0502';
        ctx.fill();
        ctx.restore();

        // Rising golden forge embers
        this.embers.forEach((ember) => {
            const ey = h - (((ember.y + t * ember.speed) % 1) * h);
            const ex = ember.x * w + Math.sin(t * 2.1 + ember.phase) * 14 + ember.drift * t * 18;
            const wrappedX = ((ex % w) + w) % w;
            const alpha = Math.max(0.15, Math.min(0.95, (ey / h) * 1.15));

            ctx.save();
            ctx.globalAlpha = alpha;
            ctx.fillStyle = ember.size > 3 ? '#fff3b0' : '#ff9f1c';
            ctx.beginPath();
            ctx.arc(wrappedX, ey, ember.size, 0, Math.PI * 2);
            ctx.fill();
            ctx.restore();
        });

        ctx.restore();
    }
}

/**
 * Coordinates the 3 distinct campaign generation animations, playing each for 10 seconds.
 */
export class CampaignProgressShowcase {
    constructor(options) {
        this.durationMs = (options && options.durationMs) || STAGE_DURATION_MS;
        this.d20Roller = options.d20Roller || null;
        this.mapAnimator = options.mapCanvas ? new RealmMapAnimator(options.mapCanvas) : null;
        this.forgeAnimator = options.forgeCanvas ? new DragonForgeAnimator(options.forgeCanvas) : null;
        this.stagePanels = options.stagePanels || [];
        this.stagePills = options.stagePills || [];
        this.stageBadgeEl = options.stageBadgeEl || null;
        this.captionEl = options.captionEl || null;
        this.subCaptionEl = options.subCaptionEl || null;

        this.stages = [
            {
                id: 'd20',
                badge: 'Animation 1 of 3 • Casting the Fate Dice',
                defaultSub: 'Rolling for destiny, plot hooks, and perilous encounters…'
            },
            {
                id: 'map',
                badge: 'Animation 2 of 3 • Charting the Realm',
                defaultSub: 'Sketching ancient kingdoms, secret roads, and forgotten strongholds…'
            },
            {
                id: 'forge',
                badge: "Animation 3 of 3 • Awakening the Dragon's Forge",
                defaultSub: 'Summoning heroes, monsters, magic items, and mythic artwork…'
            }
        ];

        this.activeIndex = 0;
        this.running = false;
        this.switchTimer = null;
    }

    start(primaryCaption) {
        this.stop();
        this.running = true;
        if (this.captionEl && primaryCaption) {
            this.captionEl.textContent = primaryCaption;
        }
        this._activateStage(0);
        this.switchTimer = window.setInterval(() => {
            if (!this.running) {
                return;
            }
            const nextIndex = (this.activeIndex + 1) % this.stages.length;
            this._activateStage(nextIndex);
        }, this.durationMs);
    }

    stop() {
        this.running = false;
        if (this.switchTimer !== null) {
            window.clearInterval(this.switchTimer);
            this.switchTimer = null;
        }
        if (this.d20Roller) {
            this.d20Roller.stop();
        }
        if (this.mapAnimator) {
            this.mapAnimator.stop();
        }
        if (this.forgeAnimator) {
            this.forgeAnimator.stop();
        }
        this.stagePills.forEach((pill) => {
            pill.classList.remove('is-active');
        });
    }

    _activateStage(index) {
        this.activeIndex = index;
        const stage = this.stages[index];

        // Stop inactive animators first
        if (this.d20Roller) {
            this.d20Roller.stop();
        }
        if (this.mapAnimator) {
            this.mapAnimator.stop();
        }
        if (this.forgeAnimator) {
            this.forgeAnimator.stop();
        }

        // Toggle visible stage panel
        this.stagePanels.forEach((panel, idx) => {
            panel.classList.toggle('is-active', idx === index);
        });

        // Restart 10-second CSS progress fill on the active stage pill
        this.stagePills.forEach((pill, idx) => {
            pill.classList.remove('is-active');
            pill.classList.toggle('is-done', idx < index);
            if (idx === index) {
                const bar = pill.querySelector('.progress-pill-fill');
                if (bar) {
                    bar.style.animation = 'none';
                    void bar.offsetWidth;
                    bar.style.animation = `progressStageFill ${this.durationMs}ms linear forwards`;
                }
                pill.classList.add('is-active');
            }
        });

        if (this.stageBadgeEl && stage) {
            this.stageBadgeEl.textContent = stage.badge;
        }
        if (this.subCaptionEl && stage) {
            this.subCaptionEl.textContent = stage.defaultSub;
        }

        // Launch the active animation
        if (index === 0 && this.d20Roller) {
            this.d20Roller.start();
        } else if (index === 1 && this.mapAnimator) {
            this.mapAnimator.start();
        } else if (index === 2 && this.forgeAnimator) {
            this.forgeAnimator.start();
        }
    }
}
