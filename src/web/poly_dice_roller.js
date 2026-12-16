/**
 * Realistic 3D Multi-Polyhedron Dice Tray Animator for Play Campaign mode.
 * Supports true 3D d4, d6, d8, d10, d12, d20, and d100 (percentile pair)
 * with quaternion tumble/bounce physics, Blinn-Phong facet shading, metallic
 * gold edges, perspective-mapped numerals, dynamic contact shadows, and sparks.
 */
(function (globalScope) {
    "use strict";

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

    function quatConjugate(q) {
        return [q[0], -q[1], -q[2], -q[3]];
    }

    function quatFromBasis(u, v, n) {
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

    function clampByte(v) {
        return Math.max(0, Math.min(255, Math.round(v)));
    }

    function buildFaceRecord(vertices, idxList, value, labelOverride) {
        const pts = idxList.map(function (i) { return vertices[i]; });
        let cx = 0, cy = 0, cz = 0;
        for (let i = 0; i < pts.length; i += 1) {
            cx += pts[i][0];
            cy += pts[i][1];
            cz += pts[i][2];
        }
        const centroid = [cx / pts.length, cy / pts.length, cz / pts.length];
        let indices = idxList.slice();
        let normal = vecNormalize(vecCross(vecSub(pts[1], pts[0]), vecSub(pts[2], pts[0])));
        if (vecDot(normal, centroid) < 0) {
            indices.reverse();
            normal = vecScale(normal, -1);
        }
        const v0 = vertices[indices[0]];
        const vUpRaw = vecSub(v0, centroid);
        const vUpProj = vecSub(vUpRaw, vecScale(normal, vecDot(vUpRaw, normal)));
        const vUp = vecNormalize(vUpProj);
        const uRight = vecNormalize(vecCross(vUp, normal));
        const vUpOrtho = vecNormalize(vecCross(normal, uRight));

        return {
            indices,
            centroid,
            normal,
            uRight,
            vUp: vUpOrtho,
            value,
            label: labelOverride !== undefined ? String(labelOverride) : String(value)
        };
    }

    function assignOppositePairs(faces, highList, pairSum) {
        const paired = new Array(faces.length).fill(false);
        let cursor = 0;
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
            const hi = highList[cursor % highList.length];
            cursor += 1;
            faces[i].value = hi;
            faces[i].label = String(hi);
            paired[i] = true;
            if (oppIdx !== -1) {
                const lo = pairSum - hi;
                faces[oppIdx].value = lo;
                faces[oppIdx].label = String(lo);
                paired[oppIdx] = true;
            }
        }
    }

    const DIE_THEMES = {
        4: { base: [122, 48, 18], key: [110, 62, 22], rim: [42, 28, 18], glyphSpan: 0.42 },
        6: { base: [34, 34, 48], key: [84, 88, 120], rim: [40, 32, 26], glyphSpan: 0.44 },
        8: { base: [14, 72, 46], key: [24, 126, 78], rim: [26, 42, 34], glyphSpan: 0.38 },
        10: { base: [18, 42, 92], key: [32, 86, 160], rim: [30, 36, 58], glyphSpan: 0.34 },
        12: { base: [76, 20, 78], key: [126, 44, 134], rim: [40, 26, 46], glyphSpan: 0.32 },
        20: { base: [42, 7, 10], key: [138, 20, 22], rim: [24, 14, 26], glyphSpan: 0.28 }
    };

    const GEO_CACHE = {};

    function buildGeometry(sides, isTensDie) {
        const cacheKey = `${sides}_${isTensDie ? "tens" : "std"}`;
        if (GEO_CACHE[cacheKey]) {
            return GEO_CACHE[cacheKey];
        }

        let vertices = [];
        let faces = [];

        if (sides === 4) {
            vertices = [
                [1, 1, 1],
                [1, -1, -1],
                [-1, 1, -1],
                [-1, -1, 1]
            ].map(vecNormalize);
            const rawFaces = [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]];
            faces = rawFaces.map(function (f, i) {
                return buildFaceRecord(vertices, f, i + 1);
            });
        } else if (sides === 6) {
            vertices = [
                [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]
            ].map(vecNormalize);
            const rawFaces = [
                [4, 5, 6, 7],
                [1, 0, 3, 2],
                [5, 1, 2, 6],
                [0, 4, 7, 3],
                [7, 6, 2, 3],
                [0, 1, 5, 4]
            ];
            faces = rawFaces.map(function (f) {
                return buildFaceRecord(vertices, f, 0);
            });
            assignOppositePairs(faces, [6, 5, 4], 7);
        } else if (sides === 8) {
            vertices = [
                [1, 0, 0], [-1, 0, 0],
                [0, 1, 0], [0, -1, 0],
                [0, 0, 1], [0, 0, -1]
            ];
            const rawFaces = [
                [2, 4, 0], [2, 0, 5], [2, 5, 1], [2, 1, 4],
                [3, 0, 4], [3, 5, 0], [3, 1, 5], [3, 4, 1]
            ];
            faces = rawFaces.map(function (f) {
                return buildFaceRecord(vertices, f, 0);
            });
            assignOppositePairs(faces, [8, 6, 7, 5], 9);
        } else if (sides === 10) {
            // Pentagonal trapezohedron: 2 apices + 2 staggered 5-vertex equatorial rings
            const r = 0.94;
            const h = 0.11;
            vertices.push([0, 1, 0]);   // 0: top apex
            vertices.push([0, -1, 0]);  // 1: bottom apex
            for (let k = 0; k < 5; k += 1) {
                const ang = (k * 2 * Math.PI) / 5;
                vertices.push(vecNormalize([r * Math.cos(ang), h, r * Math.sin(ang)]));
            }
            for (let k = 0; k < 5; k += 1) {
                const ang = ((k + 0.5) * 2 * Math.PI) / 5;
                vertices.push(vecNormalize([r * Math.cos(ang), -h, r * Math.sin(ang)]));
            }
            const upperVals = isTensDie ? [0, 20, 40, 60, 80] : [10, 2, 4, 6, 8];
            const lowerVals = isTensDie ? [10, 30, 50, 70, 90] : [1, 3, 5, 7, 9];
            for (let k = 0; k < 5; k += 1) {
                const u0 = 2 + k;
                const u1 = 2 + ((k + 1) % 5);
                const l0 = 7 + k;
                const uVal = upperVals[k];
                const uLbl = isTensDie ? (uVal === 0 ? "00" : String(uVal)) : (uVal === 10 ? "10" : String(uVal));
                faces.push(buildFaceRecord(vertices, [0, u1, l0, u0], uVal, uLbl));

                const l1 = 7 + ((k + 1) % 5);
                const lVal = lowerVals[k];
                const lLbl = isTensDie ? String(lVal) : String(lVal);
                faces.push(buildFaceRecord(vertices, [1, l0, u1, l1], lVal, lLbl));
            }
        } else if (sides === 12) {
            // Regular dodecahedron constructed as exact dual of the unit icosahedron
            const icoVerts = [
                [-1, PHI, 0], [1, PHI, 0], [-1, -PHI, 0], [1, -PHI, 0],
                [0, -1, PHI], [0, 1, PHI], [0, -1, -PHI], [0, 1, -PHI],
                [PHI, 0, -1], [PHI, 0, 1], [-PHI, 0, -1], [-PHI, 0, 1]
            ].map(vecNormalize);
            const icoFaces = [
                [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
                [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
                [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
                [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]
            ];
            vertices = icoFaces.map(function (f) {
                return vecNormalize(vecAdd(vecAdd(icoVerts[f[0]], icoVerts[f[1]]), icoVerts[f[2]]));
            });
            for (let vIdx = 0; vIdx < icoVerts.length; vIdx += 1) {
                const nAxis = icoVerts[vIdx];
                const incident = [];
                for (let fIdx = 0; fIdx < icoFaces.length; fIdx += 1) {
                    if (icoFaces[fIdx].includes(vIdx)) {
                        incident.push(fIdx);
                    }
                }
                const ref = Math.abs(nAxis[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0];
                const t1 = vecNormalize(vecCross(ref, nAxis));
                const t2 = vecNormalize(vecCross(nAxis, t1));
                incident.sort(function (a, b) {
                    const va = vertices[a];
                    const vb = vertices[b];
                    const angA = Math.atan2(vecDot(va, t2), vecDot(va, t1));
                    const angB = Math.atan2(vecDot(vb, t2), vecDot(vb, t1));
                    return angA - angB;
                });
                faces.push(buildFaceRecord(vertices, incident, 0));
            }
            assignOppositePairs(faces, [12, 10, 11, 8, 9, 7], 13);
        } else {
            // Default: exact 20-face regular icosahedron (d20)
            vertices = [
                [-1, PHI, 0], [1, PHI, 0], [-1, -PHI, 0], [1, -PHI, 0],
                [0, -1, PHI], [0, 1, PHI], [0, -1, -PHI], [0, 1, -PHI],
                [PHI, 0, -1], [PHI, 0, 1], [-PHI, 0, -1], [-PHI, 0, 1]
            ].map(vecNormalize);
            const rawFaces = [
                [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
                [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
                [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
                [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]
            ];
            faces = rawFaces.map(function (f) {
                return buildFaceRecord(vertices, f, 0);
            });
            assignOppositePairs(faces, [20, 14, 18, 12, 16, 19, 13, 17, 11, 15], 21);
        }

        const theme = DIE_THEMES[sides] || DIE_THEMES[20];
        const geo = { sides, vertices, faces, theme };
        GEO_CACHE[cacheKey] = geo;
        return geo;
    }

    function computeRestingQuatForFace(face) {
        const qLocal = quatFromBasis(face.uRight, face.vUp, face.normal);
        const tiltX = quatFromAxisAngle([1, 0, 0], -0.14);
        const tiltY = quatFromAxisAngle([0, 1, 0], 0.07);
        const qDesired = quatMultiply(tiltY, tiltX);
        return quatNormalize(quatMultiply(qDesired, quatConjugate(qLocal)));
    }

    function parseDiceSpec(expression) {
        const match = String(expression || "1d20").match(/(\d*)d(\d+)/i);
        if (!match) {
            return { count: 1, sides: 20 };
        }
        return {
            count: Math.max(1, Number.parseInt(match[1] || "1", 10) || 1),
            sides: Math.max(2, Number.parseInt(match[2] || "20", 10) || 20)
        };
    }

    function mapSidesToSupportedPoly(sides) {
        if (sides === 4 || sides === 6 || sides === 8 || sides === 10 || sides === 12 || sides === 20) {
            return sides;
        }
        if (sides <= 5) {
            return 4;
        }
        if (sides <= 7) {
            return 6;
        }
        if (sides <= 9) {
            return 8;
        }
        if (sides <= 11) {
            return 10;
        }
        if (sides <= 16) {
            return 12;
        }
        return 20;
    }

    class PlayDiceTrayAnimator {
        constructor(canvas) {
            this.canvas = canvas;
            this.ctx = canvas ? canvas.getContext("2d") : null;
            this.keyLight = vecNormalize([-0.46, 0.64, 0.72]);
            this.rimLight = vecNormalize([0.62, -0.45, 0.36]);
            this.viewDir = [0, 0, 1];
            this.rafId = null;
            this.activeResolve = null;
            this.dice = [];
            this.sparks = [];
            this.elapsed = 0;
            this.rollDuration = 0.88;
            this.settleDuration = 0.34;
            this.settled = false;
            this.onSettled = null;
            this.reducedMotion =
                typeof window !== "undefined" &&
                window.matchMedia &&
                window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        }

        _resizeCanvas() {
            if (!this.canvas) {
                return;
            }
            const dpr = Math.min(window.devicePixelRatio || 1, 2);
            const cssW = this.canvas.clientWidth || 360;
            const cssH = this.canvas.clientHeight || 190;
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

        _buildDiceInstances(rollObj) {
            const spec = parseDiceSpec(rollObj.expression);
            const rolls = Array.isArray(rollObj.rolls) ? rollObj.rolls : [rollObj.total || 20];
            const dropped = Array.isArray(rollObj.dropped) ? rollObj.dropped : [];
            const instances = [];

            if (spec.sides === 100 && rolls.length === 1) {
                // Percentile pair: tens d10 (00..90) + ones d10 (1..10)
                const rawVal = Math.max(1, Math.min(100, Number(rolls[0]) || 100));
                const tensVal = rawVal === 100 ? 0 : Math.floor(rawVal / 10) * 10;
                const onesVal = rawVal % 10 === 0 ? 10 : rawVal % 10;
                instances.push({ sides: 10, isTens: true, value: tensVal, customLabel: tensVal === 0 ? "00" : String(tensVal), dropped: false });
                instances.push({ sides: 10, isTens: false, value: onesVal, customLabel: rawVal === 100 ? "0" : String(onesVal % 10), dropped: false });
            } else {
                const polySides = mapSidesToSupportedPoly(spec.sides);
                rolls.slice(0, 4).forEach(function (val) {
                    instances.push({ sides: polySides, isTens: false, value: Number(val) || 1, customLabel: String(val), dropped: false });
                });
                dropped.slice(0, Math.max(0, 4 - instances.length)).forEach(function (val) {
                    instances.push({ sides: polySides, isTens: false, value: Number(val) || 1, customLabel: String(val), dropped: true });
                });
            }

            const count = instances.length;
            return instances.map(function (inst, idx) {
                const geo = buildGeometry(inst.sides, inst.isTens);
                let targetFace = geo.faces.find(function (f) { return f.value === inst.value; });
                if (!targetFace) {
                    targetFace = geo.faces[Math.abs(inst.value) % geo.faces.length];
                }
                const targetQuat = computeRestingQuatForFace(targetFace);
                const slotNorm = count === 1 ? 0 : (idx / (count - 1) - 0.5) * Math.min(1.15, count * 0.44);
                const dir = idx % 2 === 0 ? 1 : -1;

                return {
                    geo,
                    targetFace,
                    targetQuat,
                    customLabel: inst.customLabel,
                    dropped: inst.dropped,
                    isNat20: Boolean(rollObj.isNat20 && !inst.dropped && spec.sides === 20),
                    isNat1: Boolean(rollObj.isNat1 && !inst.dropped && spec.sides === 20),
                    slotNorm,
                    quat: quatFromAxisAngle([Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5], Math.random() * Math.PI * 2),
                    settleStartQuat: [1, 0, 0, 0],
                    omega: [
                        (9.5 + Math.random() * 5) * dir,
                        (11 + Math.random() * 5) * -dir,
                        (7 + Math.random() * 4) * dir
                    ],
                    height: 52 + idx * 10,
                    velY: 36 + Math.random() * 26,
                    offsetX: -54 * dir,
                    velX: 72 * dir,
                    settledAtStart: false
                };
            });
        }

        _spawnSparks(worldX, worldY, count, isCrit, isFail) {
            if (this.reducedMotion) {
                return;
            }
            for (let i = 0; i < count; i += 1) {
                const angle = Math.random() * Math.PI * 2;
                const speed = 35 + Math.random() * (isCrit ? 115 : 70);
                this.sparks.push({
                    x: worldX + (Math.random() - 0.5) * 14,
                    y: worldY + (Math.random() - 0.5) * 6,
                    vx: Math.cos(angle) * speed,
                    vy: -Math.abs(Math.sin(angle)) * speed * 0.75 - 24,
                    life: 0,
                    maxLife: 0.38 + Math.random() * 0.42,
                    size: (isCrit ? 2.1 : 1.5) + Math.random() * 2.1,
                    hue: isFail ? 6 + Math.random() * 14 : 36 + Math.random() * 18
                });
            }
            if (this.sparks.length > 72) {
                this.sparks.splice(0, this.sparks.length - 72);
            }
        }

        roll(rollObj, options) {
            const opts = options || {};
            this.stop(true);
            if (!this.canvas || !this.ctx) {
                if (typeof opts.onSettled === "function") {
                    opts.onSettled();
                }
                return Promise.resolve();
            }

            this._resizeCanvas();
            this.dice = this._buildDiceInstances(rollObj);
            this.sparks = [];
            this.elapsed = 0;
            this.settled = false;
            this.onSettled = typeof opts.onSettled === "function" ? opts.onSettled : null;
            this.rollDuration = this.reducedMotion ? 0.08 : 0.82;
            this.settleDuration = this.reducedMotion ? 0.14 : 0.34;

            if (this.reducedMotion) {
                this.dice.forEach(function (d) {
                    d.quat = d.targetQuat.slice();
                    d.height = 0;
                    d.offsetX = 0;
                });
            }

            return new Promise((resolve) => {
                this.activeResolve = resolve;
                let lastTime = performance.now();

                const tick = (now) => {
                    const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
                    lastTime = now;
                    this._update(dt);
                    this._render(now / 1000);

                    const totalKeepAlive = this.rollDuration + this.settleDuration + 1.2;
                    if (this.elapsed < totalKeepAlive) {
                        this.rafId = requestAnimationFrame(tick);
                    } else {
                        this.rafId = null;
                    }
                };
                this.rafId = requestAnimationFrame(tick);
            });
        }

        skipToSettled() {
            if (this.settled) {
                return;
            }
            this.dice.forEach(function (d) {
                d.quat = d.targetQuat.slice();
                d.height = 0;
                d.offsetX = 0;
            });
            this.elapsed = this.rollDuration + this.settleDuration;
            this.settled = true;
            this._render(performance.now() / 1000);
            if (this.onSettled) {
                const cb = this.onSettled;
                this.onSettled = null;
                cb();
            }
            if (this.activeResolve) {
                const res = this.activeResolve;
                this.activeResolve = null;
                res();
            }
        }

        stop(silent) {
            if (this.rafId !== null) {
                cancelAnimationFrame(this.rafId);
                this.rafId = null;
            }
            if (!silent && this.activeResolve) {
                const res = this.activeResolve;
                this.activeResolve = null;
                res();
            } else {
                this.activeResolve = null;
            }
            this.onSettled = null;
        }

        _update(dt) {
            this.elapsed += dt;

            for (let i = this.sparks.length - 1; i >= 0; i -= 1) {
                const s = this.sparks[i];
                s.life += dt;
                if (s.life >= s.maxLife) {
                    this.sparks.splice(i, 1);
                    continue;
                }
                s.x += s.vx * dt;
                s.y += s.vy * dt;
                s.vy += 130 * dt;
                s.vx *= 0.96;
            }

            if (this.reducedMotion) {
                if (!this.settled && this.elapsed >= this.rollDuration + this.settleDuration) {
                    this.settled = true;
                    if (this.onSettled) {
                        const cb = this.onSettled;
                        this.onSettled = null;
                        cb();
                    }
                    if (this.activeResolve) {
                        const res = this.activeResolve;
                        this.activeResolve = null;
                        res();
                    }
                }
                return;
            }

            const w = this.cssW || 360;
            const h = this.cssH || 190;
            const baseCy = h * 0.56;

            if (this.elapsed < this.rollDuration) {
                this.dice.forEach((d) => {
                    d.velY -= 540 * dt;
                    d.height += d.velY * dt;
                    if (d.height <= 0) {
                        d.height = 0;
                        if (Math.abs(d.velY) > 28) {
                            const strength = Math.min(1.1, Math.abs(d.velY) / 180);
                            d.velY = -d.velY * 0.46;
                            const anchorX = w * 0.5 + d.slotNorm * w * 0.44 + d.offsetX;
                            this._spawnSparks(anchorX, baseCy + 34, Math.round(6 * strength + 2), false, false);
                            d.omega[0] *= 0.84;
                            d.omega[1] *= 0.85;
                            d.omega[2] *= 0.82;
                        } else {
                            d.velY = 0;
                        }
                    }
                    d.offsetX += d.velX * dt;
                    d.velX += -d.offsetX * 7.5 * dt;
                    d.velX *= Math.pow(0.18, dt);

                    const damp = Math.pow(0.45, dt);
                    d.omega[0] *= damp;
                    d.omega[1] *= damp;
                    d.omega[2] *= damp;
                    const speed = Math.hypot(d.omega[0], d.omega[1], d.omega[2]);
                    if (speed > 0.0001) {
                        const dq = quatFromAxisAngle(d.omega, speed * dt);
                        d.quat = quatNormalize(quatMultiply(dq, d.quat));
                    }
                });
            } else if (this.elapsed < this.rollDuration + this.settleDuration) {
                const rawT = Math.min(1, (this.elapsed - this.rollDuration) / this.settleDuration);
                const eased = 1 - Math.pow(1 - rawT, 3);
                this.dice.forEach((d) => {
                    if (!d.settledAtStart) {
                        d.settleStartQuat = d.quat.slice();
                        d.settledAtStart = true;
                    }
                    d.quat = quatSlerp(d.settleStartQuat, d.targetQuat, eased);
                    d.height *= Math.pow(0.004, dt);
                    d.offsetX *= Math.pow(0.01, dt);
                });
            } else if (!this.settled) {
                this.settled = true;
                this.dice.forEach((d) => {
                    d.quat = d.targetQuat.slice();
                    d.height = 0;
                    d.offsetX = 0;
                    if (d.isNat20 || d.isNat1) {
                        const anchorX = w * 0.5 + d.slotNorm * w * 0.44;
                        this._spawnSparks(anchorX, baseCy + 28, d.isNat20 ? 22 : 12, d.isNat20, d.isNat1);
                    }
                });
                if (this.onSettled) {
                    const cb = this.onSettled;
                    this.onSettled = null;
                    cb();
                }
                if (this.activeResolve) {
                    const res = this.activeResolve;
                    this.activeResolve = null;
                    res();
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

            const count = this.dice.length || 1;
            const baseRadius = Math.min(w / (count * 2.2 + 0.9), h * 0.34);
            const radius = Math.max(28, Math.min(58, baseRadius));
            const baseCy = h * 0.54;
            const camDist = 4.3;

            this.dice.forEach((d) => {
                const cx = w * 0.5 + d.slotNorm * w * 0.44 + d.offsetX;
                const dieCy = baseCy - d.height * 0.68;
                const shadowY = baseCy + radius * 0.84;

                // Ground contact shadow
                const hFactor = Math.min(1, d.height / 70);
                const sRx = radius * (0.85 + hFactor * 0.3);
                const sRy = radius * (0.24 + hFactor * 0.08);
                const sAlpha = (d.dropped ? 0.24 : 0.42) * (1 - hFactor * 0.55);
                const sGrad = ctx.createRadialGradient(cx, shadowY, 2, cx, shadowY, sRx);
                sGrad.addColorStop(0, `rgba(24, 10, 6, ${sAlpha})`);
                sGrad.addColorStop(0.6, `rgba(34, 14, 8, ${sAlpha * 0.45})`);
                sGrad.addColorStop(1, "rgba(34, 14, 8, 0)");
                ctx.save();
                ctx.translate(cx, shadowY);
                ctx.scale(1, sRy / sRx);
                ctx.fillStyle = sGrad;
                ctx.beginPath();
                ctx.arc(0, 0, sRx, 0, Math.PI * 2);
                ctx.fill();
                ctx.restore();

                const rotatedVerts = d.geo.vertices.map((v) => quatRotateVec(d.quat, v));
                const project = (pt3) => {
                    const zFactor = camDist / (camDist - pt3[2]);
                    return {
                        x: cx + pt3[0] * radius * zFactor,
                        y: dieCy - pt3[1] * radius * zFactor,
                        z: pt3[2]
                    };
                };

                const visibleFaces = [];
                for (let i = 0; i < d.geo.faces.length; i += 1) {
                    const f = d.geo.faces[i];
                    const n = quatRotateVec(d.quat, f.normal);
                    const c3 = quatRotateVec(d.quat, f.centroid);
                    const toCam = vecNormalize([-c3[0], -c3[1], camDist - c3[2]]);
                    if (vecDot(n, toCam) <= -0.02) {
                        continue;
                    }
                    visibleFaces.push({
                        face: f,
                        normal: n,
                        centroid3: c3,
                        depth: c3[2],
                        pts: f.indices.map((idx) => project(rotatedVerts[idx]))
                    });
                }
                visibleFaces.sort((a, b) => a.depth - b.depth);

                const theme = d.geo.theme;
                const dimMult = d.dropped ? 0.55 : 1.0;

                for (let i = 0; i < visibleFaces.length; i += 1) {
                    const { face, normal, centroid3, pts } = visibleFaces[i];
                    const diffKey = Math.max(0, vecDot(normal, this.keyLight));
                    const diffRim = Math.max(0, vecDot(normal, this.rimLight));
                    const halfVec = vecNormalize(vecAdd(this.keyLight, this.viewDir));
                    const spec = Math.pow(Math.max(0, vecDot(normal, halfVec)), 26);

                    const critGlow = this.settled && d.isNat20 && face === d.targetFace ? 28 : 0;
                    const rCol = clampByte((theme.base[0] + diffKey * theme.key[0] + diffRim * theme.rim[0] + spec * 110 + critGlow) * dimMult);
                    const gCol = clampByte((theme.base[1] + diffKey * theme.key[1] + diffRim * theme.rim[1] + spec * 88 + critGlow * 0.6) * dimMult);
                    const bCol = clampByte((theme.base[2] + diffKey * theme.key[2] + diffRim * theme.rim[2] + spec * 76 + critGlow * 0.2) * dimMult);

                    ctx.beginPath();
                    ctx.moveTo(pts[0].x, pts[0].y);
                    for (let k = 1; k < pts.length; k += 1) {
                        ctx.lineTo(pts[k].x, pts[k].y);
                    }
                    ctx.closePath();
                    ctx.fillStyle = `rgb(${rCol}, ${gCol}, ${bCol})`;
                    ctx.fill();

                    // Metallic gold bevel edge
                    const edgeBright = (0.45 + diffKey * 0.45 + spec * 0.35) * (d.dropped ? 0.65 : 1);
                    ctx.strokeStyle = `rgb(${clampByte(194 * edgeBright + 40)}, ${clampByte(152 * edgeBright + 28)}, ${clampByte(54 * edgeBright + 12)})`;
                    ctx.lineWidth = 1.5;
                    ctx.lineJoin = "round";
                    ctx.stroke();

                    // Perspective-mapped engraved numeral
                    const facing = normal[2];
                    if (facing > 0.14) {
                        const uWorld = quatRotateVec(d.quat, face.uRight);
                        const vWorld = quatRotateVec(d.quat, face.vUp);
                        const span = theme.glyphSpan;
                        const p0 = project(centroid3);
                        const px = project(vecAdd(centroid3, vecScale(uWorld, span)));
                        const py = project(vecAdd(centroid3, vecScale(vWorld, -span)));

                        const unit = 64;
                        const a = (px.x - p0.x) / unit;
                        const b = (px.y - p0.y) / unit;
                        const c = (py.x - p0.x) / unit;
                        const dd = (py.y - p0.y) / unit;

                        ctx.save();
                        ctx.setTransform(a * dpr, b * dpr, c * dpr, dd * dpr, p0.x * dpr, p0.y * dpr);

                        const label = face === d.targetFace && d.customLabel ? d.customLabel : face.label;
                        const fontSize = label.length >= 2 ? 48 : 56;
                        ctx.font = `900 ${fontSize}px "Book Antiqua", Georgia, serif`;
                        ctx.textAlign = "center";
                        ctx.textBaseline = "middle";

                        const inkAlpha = Math.min(1, (facing - 0.14) * 1.9) * (d.dropped ? 0.72 : 1);
                        const shimmer = this.settled && d.isNat20 && face === d.targetFace
                            ? 0.65 + 0.35 * Math.sin(timeSec * 12)
                            : 0;

                        ctx.fillStyle = `rgba(20, 4, 4, ${(inkAlpha * 0.85).toFixed(3)})`;
                        ctx.fillText(label, 2, 3);

                        const nR = clampByte(222 + diffKey * 33 + shimmer * 30);
                        const nG = clampByte(178 + diffKey * 54 + shimmer * 35);
                        const nB = clampByte(66 + spec * 115 + shimmer * 80);
                        ctx.fillStyle = `rgba(${nR}, ${nG}, ${nB}, ${inkAlpha.toFixed(3)})`;
                        ctx.fillText(label, 0, 0);

                        if (label === "6" || label === "9") {
                            ctx.fillStyle = `rgba(${nR}, ${nG}, ${nB}, ${inkAlpha.toFixed(3)})`;
                            ctx.fillRect(-13, 27, 26, 4.5);
                        }
                        ctx.restore();
                    }
                }

                if (d.dropped && this.settled) {
                    ctx.save();
                    ctx.font = "700 10px 'Segoe UI', system-ui, sans-serif";
                    ctx.fillStyle = "#6a5a44";
                    ctx.textAlign = "center";
                    ctx.fillText("DROPPED", cx, shadowY + 14);
                    ctx.restore();
                }
            });

            // Ember sparks
            for (let i = 0; i < this.sparks.length; i += 1) {
                const s = this.sparks[i];
                const alpha = Math.max(0, 1 - s.life / s.maxLife);
                ctx.fillStyle = `hsla(${s.hue}, 96%, 62%, ${alpha.toFixed(3)})`;
                ctx.beginPath();
                ctx.arc(s.x, s.y, s.size * alpha, 0, Math.PI * 2);
                ctx.fill();
            }

            ctx.restore();
        }
    }

    globalScope.PlayDiceTrayAnimator = PlayDiceTrayAnimator;
    globalScope._polyDiceBuildGeometry = buildGeometry;
})(typeof window !== "undefined" ? window : globalThis);
