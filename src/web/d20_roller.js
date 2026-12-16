/**
 * Realistic 3D D20 (Regular Icosahedron) Dice Roller on HTML5 Canvas.
 * True 3D quaternion rotation, physically inspired bounce/tumble physics,
 * Blinn-Phong facet shading, metallic gold beveled edges, perspective-mapped
 * engraved numerals (1–20 on opposite-21 faces), contact shadow, and ember sparks.
 */

const PHI = (1 + Math.sqrt(5)) / 2;

function vecNormalize(v) {
    const len = Math.hypot(v[0], v[1], v[2]) || 1;
    return [v[0] / len, v[1] / len, v[2] / len];
}

function vecSub(a, b) {
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
}

function vecAdd(a, b) {
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
}

function vecScale(v, s) {
    return [v[0] * s, v[1] * s, v[2] * s];
}

function vecDot(a, b) {
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

function vecCross(a, b) {
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0]
    ];
}

function quatNormalize(q) {
    const len = Math.hypot(q[0], q[1], q[2], q[3]) || 1;
    return [q[0] / len, q[1] / len, q[2] / len, q[3] / len];
}

function quatMultiply(a, b) {
    const [aw, ax, ay, az] = a;
    const [bw, bx, by, bz] = b;
    return [
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw
    ];
}

function quatFromAxisAngle(axis, angle) {
    const n = vecNormalize(axis);
    const half = angle * 0.5;
    const s = Math.sin(half);
    return [Math.cos(half), n[0] * s, n[1] * s, n[2] * s];
}

function quatRotateVec(q, v) {
    const [w, x, y, z] = q;
    const [vx, vy, vz] = v;
    const tx = 2 * (y * vz - z * vy);
    const ty = 2 * (z * vx - x * vz);
    const tz = 2 * (x * vy - y * vx);
    return [
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx)
    ];
}

function quatFromBasis(u, v, n) {
    // Convert orthonormal rotation matrix [u, v, n] (columns) to quaternion [w, x, y, z]
    const m00 = u[0], m01 = v[0], m02 = n[0];
    const m10 = u[1], m11 = v[1], m12 = n[1];
    const m20 = u[2], m21 = v[2], m22 = n[2];
    const trace = m00 + m11 + m22;
    let w, x, y, z;
    if (trace > 0) {
        const s = 0.5 / Math.sqrt(trace + 1.0);
        w = 0.25 / s;
        x = (m21 - m12) * s;
        y = (m02 - m20) * s;
        z = (m10 - m01) * s;
    } else if (m00 > m11 && m00 > m22) {
        const s = 2.0 * Math.sqrt(1.0 + m00 - m11 - m22);
        w = (m21 - m12) / s;
        x = 0.25 * s;
        y = (m01 + m10) / s;
        z = (m02 + m20) / s;
    } else if (m11 > m22) {
        const s = 2.0 * Math.sqrt(1.0 + m11 - m00 - m22);
        w = (m02 - m20) / s;
        x = (m01 + m10) / s;
        y = 0.25 * s;
        z = (m12 + m21) / s;
    } else {
        const s = 2.0 * Math.sqrt(1.0 + m22 - m00 - m11);
        w = (m10 - m01) / s;
        x = (m02 + m20) / s;
        y = (m12 + m21) / s;
        z = 0.25 * s;
    }
    return quatNormalize([w, x, y, z]);
}

function quatConjugate(q) {
    return [q[0], -q[1], -q[2], -q[3]];
}

function quatSlerp(a, b, t) {
    let dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
    let target = b;
    if (dot < 0) {
        dot = -dot;
        target = [-b[0], -b[1], -b[2], -b[3]];
    }
    if (dot > 0.9995) {
        return quatNormalize([
            a[0] + t * (target[0] - a[0]),
            a[1] + t * (target[1] - a[1]),
            a[2] + t * (target[2] - a[2]),
            a[3] + t * (target[3] - a[3])
        ]);
    }
    const theta0 = Math.acos(Math.min(1, Math.max(-1, dot)));
    const theta = theta0 * t;
    const sinTheta = Math.sin(theta);
    const sinTheta0 = Math.sin(theta0);
    const s0 = Math.cos(theta) - (dot * sinTheta) / sinTheta0;
    const s1 = sinTheta / sinTheta0;
    return [
        s0 * a[0] + s1 * target[0],
        s0 * a[1] + s1 * target[1],
        s0 * a[2] + s1 * target[2],
        s0 * a[3] + s1 * target[3]
    ];
}

function buildIcosahedron() {
    const rawVerts = [
        [-1, PHI, 0], [1, PHI, 0], [-1, -PHI, 0], [1, -PHI, 0],
        [0, -1, PHI], [0, 1, PHI], [0, -1, -PHI], [0, 1, -PHI],
        [PHI, 0, -1], [PHI, 0, 1], [-PHI, 0, -1], [-PHI, 0, 1]
    ];
    const vertices = rawVerts.map(vecNormalize);

    const rawFaces = [
        [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
        [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
        [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
        [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]
    ];

    const faces = rawFaces.map((idxList) => {
        let [a, b, c] = idxList;
        const va = vertices[a];
        const vb = vertices[b];
        const vc = vertices[c];
        const centroid = vecScale(vecAdd(vecAdd(va, vb), vc), 1 / 3);
        let normal = vecNormalize(vecCross(vecSub(vb, va), vecSub(vc, va)));
        if (vecDot(normal, centroid) < 0) {
            [b, c] = [c, b];
            normal = vecScale(normal, -1);
        }
        const vA = vertices[a];
        const vB = vertices[b];
        const vC = vertices[c];
        const baseMid = vecScale(vecAdd(vB, vC), 0.5);
        const vUp = vecNormalize(vecSub(vA, baseMid));
        const uRight = vecNormalize(vecCross(vUp, normal));
        // Re-orthogonalize vUp strictly perpendicular to normal and uRight
        const vUpOrtho = vecNormalize(vecCross(normal, uRight));

        return {
            indices: [a, b, c],
            centroid,
            normal,
            uRight,
            vUp: vUpOrtho,
            value: 0
        };
    });

    // Assign standard D20 opposite-face pairs summing to 21 (20 opposite 1, 19 opposite 2, ...)
    const paired = new Array(faces.length).fill(false);
    const highNumbers = [20, 14, 18, 12, 16, 19, 13, 17, 11, 15];
    let pairCursor = 0;

    for (let i = 0; i < faces.length; i += 1) {
        if (paired[i]) {
            continue;
        }
        let oppIdx = -1;
        let minDot = 1;
        for (let j = i + 1; j < faces.length; j += 1) {
            if (paired[j]) {
                continue;
            }
            const d = vecDot(faces[i].normal, faces[j].normal);
            if (d < minDot) {
                minDot = d;
                oppIdx = j;
            }
        }
        const hi = highNumbers[pairCursor % highNumbers.length];
        pairCursor += 1;
        faces[i].value = hi;
        paired[i] = true;
        if (oppIdx !== -1) {
            faces[oppIdx].value = 21 - hi;
            paired[oppIdx] = true;
        }
    }

    return { vertices, faces };
}

function clampByte(v) {
    return Math.max(0, Math.min(255, Math.round(v)));
}

export class RealisticD20Roller {
    constructor(canvas, options = {}) {
        this.canvas = canvas;
        this.ctx = canvas ? canvas.getContext('2d') : null;
        this.onFaceSettled = typeof options.onFaceSettled === 'function' ? options.onFaceSettled : null;
        this.onRollStarted = typeof options.onRollStarted === 'function' ? options.onRollStarted : null;

        const geo = buildIcosahedron();
        this.vertices = geo.vertices;
        this.faces = geo.faces;
        this.faceByValue = new Map(this.faces.map((f) => [f.value, f]));

        this.running = false;
        this.rafId = null;
        this.lastTime = 0;

        // Lighting vectors (world space: +X right, +Y up, +Z toward viewer)
        this.keyLight = vecNormalize([-0.48, 0.62, 0.72]);
        this.rimLight = vecNormalize([0.65, -0.45, 0.35]);
        this.viewDir = [0, 0, 1];

        // Die pose & physics state
        this.quat = [1, 0, 0, 0];
        this.omega = [0, 0, 0];
        this.targetQuat = [1, 0, 0, 0];
        this.targetValue = 20;
        this.rollCount = 0;

        // Roll cycle phases: 'rolling' -> 'settling' -> 'paused'
        this.phase = 'rolling';
        this.phaseTime = 0;
        this.rollDuration = 1.9;
        this.settleDuration = 0.55;
        this.pauseDuration = 1.25;
        this.settleStartQuat = [1, 0, 0, 0];

        // Parabolic bounce & table offset
        this.height = 0;
        this.velY = 0;
        this.offsetX = 0;
        this.velX = 0;
        this.offsetY = 0;
        this.velZ = 0;
        this.glowPulse = 0;

        // Ambient ember sparks on table impact
        this.sparks = [];

        this.reducedMotion =
            typeof window !== 'undefined' &&
            window.matchMedia &&
            window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    }

    _computeRestingQuatForFace(face) {
        // Rotate face's local frame [uRight, vUp, normal] to align with camera frame
        // with a subtle natural tabletop tilt so adjacent bevels catch the light.
        const qLocal = quatFromBasis(face.uRight, face.vUp, face.normal);
        const tiltX = quatFromAxisAngle([1, 0, 0], -0.14);
        const tiltY = quatFromAxisAngle([0, 1, 0], 0.08);
        const qDesired = quatMultiply(tiltY, tiltX);
        return quatNormalize(quatMultiply(qDesired, quatConjugate(qLocal)));
    }

    _spawnImpactSparks(count, intensity = 1) {
        if (this.reducedMotion) {
            return;
        }
        for (let i = 0; i < count; i += 1) {
            const angle = Math.random() * Math.PI * 2;
            const speed = (38 + Math.random() * 88) * intensity;
            this.sparks.push({
                x: this.offsetX + (Math.random() - 0.5) * 18,
                y: 44 + (Math.random() - 0.5) * 8,
                vx: Math.cos(angle) * speed,
                vy: -Math.abs(Math.sin(angle)) * speed * 0.7 - 25 * intensity,
                life: 0,
                maxLife: 0.45 + Math.random() * 0.45,
                size: 1.5 + Math.random() * 2.4,
                hue: 34 + Math.random() * 20
            });
        }
        if (this.sparks.length > 48) {
            this.sparks.splice(0, this.sparks.length - 48);
        }
    }

    _beginThrow() {
        this.rollCount += 1;
        // Dramatic Natural 20 on the first roll when "Awaken the Dragon" is pushed,
        // then exciting varied high/dramatic rolls on subsequent cycles while generating.
        const dramaticPool = [20, 18, 19, 15, 20, 17, 14, 16, 19, 12];
        const chosen =
            this.rollCount === 1
                ? 20
                : dramaticPool[(this.rollCount + Math.floor(Math.random() * 3)) % dramaticPool.length];
        this.targetValue = chosen;
        const targetFace = this.faceByValue.get(chosen) || this.faces[0];
        this.targetQuat = this._computeRestingQuatForFace(targetFace);

        this.phase = 'rolling';
        this.phaseTime = 0;
        this.rollDuration = this.rollCount === 1 ? 1.85 : 1.65;
        this.settleDuration = 0.52;
        this.pauseDuration = chosen === 20 ? 1.45 : 1.05;
        this.glowPulse = 0;

        // Energetic 3D tumble velocity
        const dir = this.rollCount % 2 === 1 ? 1 : -1;
        this.omega = [
            (7.5 + Math.random() * 4.5) * (Math.random() < 0.5 ? 1 : -1),
            (9.0 + Math.random() * 5.0) * dir,
            (5.5 + Math.random() * 3.5) * -dir
        ];

        // Start slightly aloft and sweeping gently into center
        this.height = 56;
        this.velY = 48;
        this.offsetX = -38 * dir;
        this.velX = 46 * dir;
        this.offsetY = -12;
        this.velZ = 14;

        if (this.onRollStarted) {
            this.onRollStarted(this.rollCount);
        }
    }

    start() {
        if (!this.canvas || !this.ctx) {
            return;
        }
        if (this.running) {
            this._beginThrow();
            return;
        }
        this.running = true;
        this.rollCount = 0;
        this.sparks = [];
        this._resizeCanvas();
        this._beginThrow();
        this.lastTime = performance.now();
        const loop = (now) => {
            if (!this.running) {
                return;
            }
            const dt = Math.min(0.05, Math.max(0.001, (now - this.lastTime) / 1000));
            this.lastTime = now;
            this._update(dt);
            this._render(now / 1000);
            this.rafId = requestAnimationFrame(loop);
        };
        this.rafId = requestAnimationFrame(loop);
    }

    stop() {
        this.running = false;
        if (this.rafId !== null) {
            cancelAnimationFrame(this.rafId);
            this.rafId = null;
        }
    }

    _resizeCanvas() {
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const cssW = this.canvas.clientWidth || 260;
        const cssH = this.canvas.clientHeight || 220;
        const targetW = Math.round(cssW * dpr);
        const targetH = Math.round(cssH * dpr);
        if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
            this.canvas.width = targetW;
            this.canvas.height = targetH;
        }
        this.dpr = dpr;
        this.cssW = cssW;
        this.cssH = cssH;
    }

    _update(dt) {
        // Update sparks
        for (let i = this.sparks.length - 1; i >= 0; i -= 1) {
            const s = this.sparks[i];
            s.life += dt;
            if (s.life >= s.maxLife) {
                this.sparks.splice(i, 1);
                continue;
            }
            s.x += s.vx * dt;
            s.y += s.vy * dt;
            s.vy += 120 * dt;
            s.vx *= 0.96;
        }

        if (this.reducedMotion) {
            const spin = quatFromAxisAngle([0.35, 1, 0.2], dt * 0.7);
            this.quat = quatNormalize(quatMultiply(spin, this.quat));
            this.height = 0;
            this.offsetX = 0;
            this.offsetY = 0;
            return;
        }

        this.phaseTime += dt;

        if (this.phase === 'rolling') {
            // Gravity + realistic tabletop bounces
            this.velY -= 470 * dt;
            this.height += this.velY * dt;
            if (this.height <= 0) {
                this.height = 0;
                if (Math.abs(this.velY) > 26) {
                    const impactStrength = Math.min(1.2, Math.abs(this.velY) / 180);
                    this.velY = -this.velY * 0.48;
                    this._spawnImpactSparks(Math.round(8 * impactStrength + 3), impactStrength);
                    // Slight kick to spin on bounce
                    this.omega[0] *= 0.84;
                    this.omega[1] *= 0.86;
                    this.omega[2] *= 0.82;
                } else {
                    this.velY = 0;
                }
            }

            // Gentle drift toward center of rolling tray
            this.offsetX += this.velX * dt;
            this.velX += -this.offsetX * 5.2 * dt;
            this.velX *= Math.pow(0.24, dt);

            this.offsetY += this.velZ * dt;
            this.velZ += -this.offsetY * 5.2 * dt;
            this.velZ *= Math.pow(0.24, dt);

            // Angular damping & quaternion integration
            const damp = Math.pow(0.42, dt);
            this.omega[0] *= damp;
            this.omega[1] *= damp;
            this.omega[2] *= damp;

            const speed = Math.hypot(this.omega[0], this.omega[1], this.omega[2]);
            if (speed > 0.0001) {
                const dq = quatFromAxisAngle(this.omega, speed * dt);
                this.quat = quatNormalize(quatMultiply(dq, this.quat));
            }

            if (this.phaseTime >= this.rollDuration) {
                this.phase = 'settling';
                this.phaseTime = 0;
                this.settleStartQuat = [...this.quat];
            }
        } else if (this.phase === 'settling') {
            const rawT = Math.min(1, this.phaseTime / this.settleDuration);
            // Smooth cubic ease-out into exact flat resting pose
            const eased = 1 - Math.pow(1 - rawT, 3);
            this.quat = quatSlerp(this.settleStartQuat, this.targetQuat, eased);
            this.height *= Math.pow(0.008, dt);
            this.offsetX *= Math.pow(0.02, dt);
            this.offsetY *= Math.pow(0.02, dt);

            if (rawT >= 1) {
                this.quat = [...this.targetQuat];
                this.height = 0;
                this.offsetX = 0;
                this.offsetY = 0;
                this.phase = 'paused';
                this.phaseTime = 0;
                this.glowPulse = 1;
                if (this.targetValue === 20) {
                    this._spawnImpactSparks(16, 1.15);
                }
                if (this.onFaceSettled) {
                    this.onFaceSettled(this.targetValue);
                }
            }
        } else {
            // Brief dramatic resting pause on the rolled face before next roll
            this.glowPulse = Math.max(0, 1 - this.phaseTime / this.pauseDuration);
            if (this.phaseTime >= this.pauseDuration) {
                this._beginThrow();
            }
        }
    }

    _render(timeSec) {
        this._resizeCanvas();
        const ctx = this.ctx;
        const dpr = this.dpr;
        const w = this.cssW;
        const h = this.cssH;

        ctx.save();
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);

        const cx = w * 0.5 + this.offsetX;
        const baseCy = h * 0.5 + 4 + this.offsetY;
        const dieCy = baseCy - this.height * 0.72;
        const radius = Math.min(w, h) * 0.34;
        const camDist = 4.2;

        // 1. Subtle arcane golden compass ring on the parchment tabletop
        const ringY = baseCy + radius * 0.78;
        ctx.save();
        ctx.translate(w * 0.5, ringY);
        ctx.scale(1, 0.32);
        const ringAlpha = 0.22 + (this.targetValue === 20 ? this.glowPulse * 0.35 : 0);
        const ringGrad = ctx.createRadialGradient(0, 0, radius * 0.3, 0, 0, radius * 1.45);
        ringGrad.addColorStop(0, `rgba(212, 175, 55, ${ringAlpha * 0.7})`);
        ringGrad.addColorStop(0.65, `rgba(139, 0, 0, ${ringAlpha * 0.35})`);
        ringGrad.addColorStop(1, 'rgba(139, 0, 0, 0)');
        ctx.fillStyle = ringGrad;
        ctx.beginPath();
        ctx.arc(0, 0, radius * 1.45, 0, Math.PI * 2);
        ctx.fill();

        ctx.strokeStyle = `rgba(186, 142, 42, ${0.32 + this.glowPulse * 0.3})`;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(0, 0, radius * 1.15, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();

        // 2. Dynamic ground contact shadow (shrinks & sharpens as die hits table)
        const heightFactor = Math.min(1, this.height / 75);
        const shadowRx = radius * (0.86 + heightFactor * 0.32);
        const shadowRy = radius * (0.25 + heightFactor * 0.08);
        const shadowAlpha = 0.44 * (1 - heightFactor * 0.55);
        const shadowGrad = ctx.createRadialGradient(cx, ringY, 2, cx, ringY, shadowRx);
        shadowGrad.addColorStop(0, `rgba(24, 10, 6, ${shadowAlpha})`);
        shadowGrad.addColorStop(0.55, `rgba(34, 14, 8, ${shadowAlpha * 0.5})`);
        shadowGrad.addColorStop(1, 'rgba(34, 14, 8, 0)');
        ctx.save();
        ctx.translate(cx, ringY);
        ctx.scale(1, shadowRy / shadowRx);
        ctx.fillStyle = shadowGrad;
        ctx.beginPath();
        ctx.arc(0, 0, shadowRx, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        // 3. Transform vertices & project helper
        const rotatedVerts = this.vertices.map((v) => quatRotateVec(this.quat, v));
        const project = (pt3) => {
            const zFactor = camDist / (camDist - pt3[2]);
            return {
                x: cx + pt3[0] * radius * zFactor,
                y: dieCy - pt3[1] * radius * zFactor,
                z: pt3[2],
                scale: zFactor
            };
        };

        // 4. Collect front-facing facets and painter-sort back-to-front
        const visibleFaces = [];
        for (let i = 0; i < this.faces.length; i += 1) {
            const f = this.faces[i];
            const n = quatRotateVec(this.quat, f.normal);
            const c3 = quatRotateVec(this.quat, f.centroid);
            // Perspective visibility check: dot(normal, cameraPos - centroid) > 0
            const toCam = vecNormalize([-c3[0], -c3[1], camDist - c3[2]]);
            if (vecDot(n, toCam) <= -0.02) {
                continue;
            }
            const pA = project(rotatedVerts[f.indices[0]]);
            const pB = project(rotatedVerts[f.indices[1]]);
            const pC = project(rotatedVerts[f.indices[2]]);
            visibleFaces.push({
                face: f,
                normal: n,
                centroid3: c3,
                depth: c3[2],
                pts: [pA, pB, pC]
            });
        }
        visibleFaces.sort((a, b) => a.depth - b.depth);

        // 5. Render each facet with realistic enamel lighting, bevel, and perspective numeral
        for (let i = 0; i < visibleFaces.length; i += 1) {
            const item = visibleFaces[i];
            const { face, normal, centroid3, pts } = item;

            const diffKey = Math.max(0, vecDot(normal, this.keyLight));
            const diffRim = Math.max(0, vecDot(normal, this.rimLight));
            const halfVec = vecNormalize(vecAdd(this.keyLight, this.viewDir));
            const spec = Math.pow(Math.max(0, vecDot(normal, halfVec)), 28);

            // Dragonblood crimson enamel base with subtle ambient + key + rim + specular sheen
            const isCritHighlight =
                face.value === 20 && this.phase === 'paused' && this.targetValue === 20;
            const critBoost = isCritHighlight ? this.glowPulse * 24 : 0;

            const rCol = clampByte(42 + diffKey * 138 + diffRim * 24 + spec * 115 + critBoost);
            const gCol = clampByte(7 + diffKey * 20 + diffRim * 14 + spec * 88 + critBoost * 0.55);
            const bCol = clampByte(10 + diffKey * 22 + diffRim * 26 + spec * 78 + critBoost * 0.2);

            // Slight per-facet linear gradient to mimic curved resin specular falloff
            const grad = ctx.createLinearGradient(pts[0].x, pts[0].y, (pts[1].x + pts[2].x) * 0.5, (pts[1].y + pts[2].y) * 0.5);
            grad.addColorStop(0, `rgb(${clampByte(rCol + 16)}, ${clampByte(gCol + 8)}, ${clampByte(bCol + 6)})`);
            grad.addColorStop(1, `rgb(${clampByte(rCol - 14)}, ${clampByte(gCol - 5)}, ${clampByte(bCol - 4)})`);

            ctx.beginPath();
            ctx.moveTo(pts[0].x, pts[0].y);
            ctx.lineTo(pts[1].x, pts[1].y);
            ctx.lineTo(pts[2].x, pts[2].y);
            ctx.closePath();
            ctx.fillStyle = grad;
            ctx.fill();

            // Subtle inner bevel highlight for crisp machined polyhedral feel
            const c2 = project(centroid3);
            ctx.save();
            ctx.beginPath();
            for (let k = 0; k < 3; k += 1) {
                const bx = c2.x + (pts[k].x - c2.x) * 0.9;
                const by = c2.y + (pts[k].y - c2.y) * 0.9;
                if (k === 0) {
                    ctx.moveTo(bx, by);
                } else {
                    ctx.lineTo(bx, by);
                }
            }
            ctx.closePath();
            ctx.strokeStyle = `rgba(255, 224, 150, ${(0.08 + spec * 0.42).toFixed(3)})`;
            ctx.lineWidth = 0.9;
            ctx.stroke();
            ctx.restore();

            // Metallic gold chamfered edges reacting to light angle
            const edgeBright = 0.45 + diffKey * 0.45 + spec * 0.35;
            const eR = clampByte(192 * edgeBright + 45);
            const eG = clampByte(150 * edgeBright + 30);
            const eB = clampByte(55 * edgeBright + 12);
            ctx.strokeStyle = `rgb(${eR}, ${eG}, ${eB})`;
            ctx.lineWidth = 1.65;
            ctx.lineJoin = 'round';
            ctx.stroke();

            // 6. True perspective-mapped engraved gold numeral on the facet
            const facing = normal[2];
            if (facing > 0.14) {
                const uWorld = quatRotateVec(this.quat, face.uRight);
                const vWorld = quatRotateVec(this.quat, face.vUp);
                const glyphSpan = 0.28;
                const p0 = project(centroid3);
                const px = project(vecAdd(centroid3, vecScale(uWorld, glyphSpan)));
                const py = project(vecAdd(centroid3, vecScale(vWorld, -glyphSpan)));

                // Map local 64-unit coordinate square onto the projected triangle tangent plane
                const unit = 64;
                const a = (px.x - p0.x) / unit;
                const b = (px.y - p0.y) / unit;
                const c = (py.x - p0.x) / unit;
                const d = (py.y - p0.y) / unit;

                ctx.save();
                ctx.setTransform(
                    a * dpr,
                    b * dpr,
                    c * dpr,
                    d * dpr,
                    p0.x * dpr,
                    p0.y * dpr
                );

                const label = String(face.value);
                const fontSize = label.length >= 2 ? 52 : 58;
                ctx.font = `900 ${fontSize}px "Cinzel", "Book Antiqua", Georgia, serif`;
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';

                const inkAlpha = Math.min(1, (facing - 0.14) * 1.9);
                const shimmer = isCritHighlight
                    ? 0.65 + 0.35 * Math.sin(timeSec * 11)
                    : 0;

                // Recessed dark engraving shadow
                ctx.fillStyle = `rgba(22, 2, 2, ${(inkAlpha * 0.85).toFixed(3)})`;
                ctx.fillText(label, 2.2, 3.2);

                // Burnished gold numeral fill
                const nR = clampByte(218 + diffKey * 37 + shimmer * 30);
                const nG = clampByte(174 + diffKey * 58 + shimmer * 35);
                const nB = clampByte(64 + spec * 120 + shimmer * 85);
                ctx.fillStyle = `rgba(${nR}, ${nG}, ${nB}, ${inkAlpha.toFixed(3)})`;
                ctx.fillText(label, 0, 0);

                // Classic orientation dot/bar under 6 and 9 (just like a real D&D D20)
                if (face.value === 6 || face.value === 9) {
                    ctx.fillStyle = `rgba(22, 2, 2, ${(inkAlpha * 0.8).toFixed(3)})`;
                    ctx.fillRect(-13, 30, 26, 4.5);
                    ctx.fillStyle = `rgba(${nR}, ${nG}, ${nB}, ${inkAlpha.toFixed(3)})`;
                    ctx.fillRect(-14, 28, 26, 4.5);
                }

                ctx.restore();
            }
        }

        // 7. Rising golden dragon-ember sparks on table bounces / Natural 20
        for (let i = 0; i < this.sparks.length; i += 1) {
            const s = this.sparks[i];
            const alpha = Math.max(0, 1 - s.life / s.maxLife);
            ctx.fillStyle = `hsla(${s.hue}, 96%, 64%, ${alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(w * 0.5 + s.x, baseCy + s.y, s.size * alpha, 0, Math.PI * 2);
            ctx.fill();
        }

        ctx.restore();
    }
}
