(function () {
    "use strict";

    const campaignId = document.body.getAttribute("data-campaign-id") || "";
    const bootstrapEl = document.getElementById("autoplayBootstrapData");
    let bootstrapData = { heroes: [], monsters: [], defaultTurns: 6 };
    if (bootstrapEl && bootstrapEl.textContent) {
        try {
            bootstrapData = JSON.parse(bootstrapEl.textContent);
        } catch (_err) {
            // Fallback to empty pools
        }
    }

    const jobStatusBadge = document.getElementById("jobStatusBadge");
    const jobHeading = document.getElementById("jobHeading");
    const jobStageText = document.getElementById("jobStageText");
    const jobPercentText = document.getElementById("jobPercentText");
    const progressTrack = document.getElementById("autoplayProgressTrack");
    const progressFill = document.getElementById("autoplayProgressFill");
    const turnsPerHourSelect = document.getElementById("turnsPerHourSelect");
    const includeSceneArtToggle = document.getElementById("includeSceneArtToggle");
    const restartAutoplayBtn = document.getElementById("restartAutoplayBtn");
    const pdfReadyBanner = document.getElementById("pdfReadyBanner");
    const pdfReadySummary = document.getElementById("pdfReadySummary");
    const pdfReadyEpilogue = document.getElementById("pdfReadyEpilogue");
    const downloadChroniclePdfBtn = document.getElementById("downloadChroniclePdfBtn");
    const autoplayErrorBanner = document.getElementById("autoplayErrorBanner");

    const battleCanvas = document.getElementById("battleArenaCanvas");
    const battleHeroSelect = document.getElementById("battleHeroSelect");
    const battleWaveNum = document.getElementById("battleWaveNum");
    const battleSlainCount = document.getElementById("battleSlainCount");
    const battleTotalDamage = document.getElementById("battleTotalDamage");
    const battleCritCount = document.getElementById("battleCritCount");
    const battleChargePct = document.getElementById("battleChargePct");
    const battleTicker = document.getElementById("battleTicker");
    const battleOutcomeOverlay = document.getElementById("battleOutcomeOverlay");
    const battleOutcomeTitle = document.getElementById("battleOutcomeTitle");
    const battleOutcomeDesc = document.getElementById("battleOutcomeDesc");
    const battleContinueBtn = document.getElementById("battleContinueBtn");
    const btnMelee = document.getElementById("btnMelee");
    const btnSpell = document.getElementById("btnSpell");
    const btnSpellSub = document.getElementById("btnSpellSub");
    const btnGuard = document.getElementById("btnGuard");
    const btnPotion = document.getElementById("btnPotion");
    const btnPotionSub = document.getElementById("btnPotionSub");
    const btnSmite = document.getElementById("btnSmite");
    const btnSmiteSub = document.getElementById("btnSmiteSub");

    let activeJobId = null;
    let pollTimerId = null;
    let isStartingJob = false;

    function stopPolling() {
        if (pollTimerId) {
            clearInterval(pollTimerId);
            pollTimerId = null;
        }
    }

    function showError(msg) {
        if (!autoplayErrorBanner) return;
        autoplayErrorBanner.textContent = msg;
        autoplayErrorBanner.style.display = "block";
    }

    function clearError() {
        if (!autoplayErrorBanner) return;
        autoplayErrorBanner.textContent = "";
        autoplayErrorBanner.style.display = "none";
    }

    function renderJobState(job) {
        if (!job) return;
        const pct = Math.max(0, Math.min(100, Number(job.percent) || 0));
        if (progressFill) {
            progressFill.style.width = `${pct}%`;
        }
        if (progressTrack) {
            progressTrack.setAttribute("aria-valuenow", String(pct));
        }
        if (jobPercentText) {
            jobPercentText.textContent = `${pct}%`;
        }
        if (jobStageText) {
            jobStageText.textContent = job.stage || "Simulating campaign in memory…";
        }

        const status = job.status || "playing";
        if (status === "completed" && job.pdfReady && job.downloadUrl) {
            stopPolling();
            if (jobStatusBadge) {
                jobStatusBadge.textContent = "Complete";
                jobStatusBadge.className = "status-badge is-complete";
            }
            if (jobHeading) {
                jobHeading.textContent = "Campaign Played & Chronicle PDF Ready!";
            }
            if (restartAutoplayBtn) {
                restartAutoplayBtn.disabled = false;
            }
            if (downloadChroniclePdfBtn) {
                downloadChroniclePdfBtn.href = job.downloadUrl;
                if (job.pdfFilename) {
                    downloadChroniclePdfBtn.setAttribute("download", job.pdfFilename);
                }
            }
            if (job.summary && job.summary.stats && pdfReadySummary) {
                const st = job.summary.stats;
                const sessCount = st.sessionsPlayed || 1;
                const sessLabel = sessCount === 1 ? "1 session" : `${sessCount} sessions`;
                const hrsTxt = st.totalHours ? `${st.totalHours}h, ` : "";
                const rpTxt =
                    typeof st.roleplayTurns === "number" && typeof st.battleTurns === "number"
                        ? ` (${st.roleplayTurns} roleplay, ${st.battleTurns} battle)`
                        : "";
                pdfReadySummary.textContent =
                    `Played ${sessLabel} (${hrsTxt}${st.turnsPlayed} turns${rpTxt}) in memory • ` +
                    `${st.totalRolls} D&D 5e rolls (${st.nat20Count || 0} Nat 20s) • ` +
                    `${st.survivingParty}/${st.partySize} heroes standing.`;
            }
            if (pdfReadyEpilogue) {
                const ep = (job.summary && job.summary.epiloguePreview) || "";
                pdfReadyEpilogue.textContent = ep;
                pdfReadyEpilogue.style.display = ep ? "block" : "none";
            }
            if (pdfReadyBanner) {
                pdfReadyBanner.style.display = "flex";
            }
        } else if (status === "failed") {
            stopPolling();
            if (jobStatusBadge) {
                jobStatusBadge.textContent = "Failed";
                jobStatusBadge.className = "status-badge is-failed";
            }
            if (jobHeading) {
                jobHeading.textContent = "AI Playthrough Encountered an Error";
            }
            if (restartAutoplayBtn) {
                restartAutoplayBtn.disabled = false;
            }
            showError(job.error || "Unable to complete the AI playthrough.");
        } else {
            if (jobStatusBadge) {
                jobStatusBadge.textContent =
                    status === "rendering_pdf" ? "Binding PDF" : "Simulating in Memory";
                jobStatusBadge.className = "status-badge is-running";
            }
            if (jobHeading) {
                jobHeading.textContent =
                    status === "rendering_pdf"
                        ? "Binding Your Adventure Chronicle PDF…"
                        : "AI Party is Playing Your Campaign in Memory…";
            }
            if (pdfReadyBanner) {
                pdfReadyBanner.style.display = "none";
            }
        }
    }

    async function pollJobStatus() {
        if (!activeJobId) return;
        try {
            const resp = await fetch(
                `/api/campaigns/${encodeURIComponent(campaignId)}/autoplay/${encodeURIComponent(activeJobId)}/status`,
                { headers: { Accept: "application/json" } }
            );
            if (resp.status === 401) {
                window.location.href = "/login";
                return;
            }
            if (!resp.ok) {
                throw new Error(`Status check failed (${resp.status})`);
            }
            const data = await resp.json();
            if (data && data.job) {
                renderJobState(data.job);
            }
        } catch (err) {
            console.error("Error polling auto-play job:", err);
        }
    }

    async function startAutoPlayJob() {
        if (isStartingJob || !campaignId) return;
        isStartingJob = true;
        stopPolling();
        clearError();
        if (pdfReadyBanner) {
            pdfReadyBanner.style.display = "none";
        }
        if (restartAutoplayBtn) {
            restartAutoplayBtn.disabled = true;
        }
        renderJobState({
            status: "queued",
            stage: "Launching AI Dungeon Master & adventuring party in memory…",
            percent: 3
        });

        const rawTph = turnsPerHourSelect ? turnsPerHourSelect.value : "auto";
        const turnsPerHour = rawTph === "auto" ? "auto" : parseInt(rawTph, 10);
        const includeSceneImages = Boolean(includeSceneArtToggle && includeSceneArtToggle.checked);

        try {
            const resp = await fetch(
                `/api/campaigns/${encodeURIComponent(campaignId)}/autoplay/start`,
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        Accept: "application/json"
                    },
                    body: JSON.stringify({
                        turnsPerHour:
                            turnsPerHour === "auto" || !Number.isFinite(turnsPerHour)
                                ? "auto"
                                : turnsPerHour,
                        includeSceneImages: includeSceneImages
                    })
                }
            );
            if (resp.status === 401) {
                window.location.href = "/login";
                return;
            }
            const data = await resp.json().catch(function () {
                return {};
            });
            if (!resp.ok) {
                throw new Error(data.error || `Failed to start AI playthrough (${resp.status})`);
            }
            if (data.job) {
                activeJobId = data.job.jobId;
                renderJobState(data.job);
                if (data.job.status !== "completed" && data.job.status !== "failed") {
                    pollTimerId = setInterval(pollJobStatus, 1400);
                }
            }
        } catch (err) {
            renderJobState({
                status: "failed",
                stage: "Could not start the AI playthrough.",
                percent: 0,
                error: err.message
            });
        } finally {
            isStartingJob = false;
        }
    }

    // Wire up interactive D&D Battle Mini-Game
    let battleGame = null;
    if (battleCanvas && typeof window.DnDBattleMiniGame === "function") {
        battleGame = new window.DnDBattleMiniGame({
            canvas: battleCanvas,
            heroes: bootstrapData.heroes || [],
            monsters: bootstrapData.monsters || [],
            onStateChange: function (state) {
                if (battleWaveNum) battleWaveNum.textContent = String(state.wave);
                if (battleSlainCount) battleSlainCount.textContent = String(state.monstersSlain);
                if (battleTotalDamage) battleTotalDamage.textContent = String(state.totalDamageDealt);
                if (battleCritCount) battleCritCount.textContent = String(state.critCount);
                if (battleChargePct) battleChargePct.textContent = `${state.hero.charge}%`;

                const actionsDisabled = state.turnLocked || state.battleOutcome !== "ongoing";
                if (btnMelee) btnMelee.disabled = actionsDisabled;
                if (btnGuard) btnGuard.disabled = actionsDisabled;
                if (btnSpell) btnSpell.disabled = actionsDisabled || state.hero.spellSlots <= 0;
                if (btnSpellSub) {
                    btnSpellSub.textContent = `[2] 2d6+4 • ${state.hero.spellSlots} slots`;
                }
                if (btnPotion) btnPotion.disabled = actionsDisabled || state.hero.potions <= 0;
                if (btnPotionSub) {
                    btnPotionSub.textContent = `[4] 2d4+3 HP • ${state.hero.potions} left`;
                }
                if (btnSmite) btnSmite.disabled = actionsDisabled || state.hero.charge < 100;
                if (btnSmiteSub) {
                    btnSmiteSub.textContent =
                        state.hero.charge >= 100
                            ? "[5] READY! 3d8+mod"
                            : `[5] Charge ${state.hero.charge}%`;
                }
                if (btnSmite) {
                    btnSmite.classList.toggle("is-ready", state.hero.charge >= 100);
                }

                if (battleOutcomeOverlay) {
                    if (state.battleOutcome === "victory") {
                        battleOutcomeOverlay.style.display = "flex";
                        if (battleOutcomeTitle) battleOutcomeTitle.textContent = `Wave ${state.wave} Cleared!`;
                        if (battleOutcomeDesc) {
                            battleOutcomeDesc.textContent =
                                `${state.monster.name} falls! You catch your breath (+HP, +1 Spell Slot, +1 Potion).`;
                        }
                        if (battleContinueBtn) battleContinueBtn.textContent = `Fight Wave ${state.wave + 1} →`;
                    } else if (state.battleOutcome === "defeat") {
                        battleOutcomeOverlay.style.display = "flex";
                        if (battleOutcomeTitle) battleOutcomeTitle.textContent = "Hero Fallen!";
                        if (battleOutcomeDesc) {
                            battleOutcomeDesc.textContent =
                                `You slew ${state.monstersSlain} foe(s) and dealt ${state.totalDamageDealt} total damage.`;
                        }
                        if (battleContinueBtn) battleContinueBtn.textContent = "Revive & Fight Again";
                    } else {
                        battleOutcomeOverlay.style.display = "none";
                    }
                }

                if (battleTicker) {
                    battleTicker.textContent = "";
                    (state.logLines || []).slice(0, 3).forEach(function (line, idx) {
                        const div = document.createElement("div");
                        div.className = "battle-ticker-line" + (idx === 0 ? " is-latest" : "");
                        div.textContent = line;
                        battleTicker.appendChild(div);
                    });
                }
            }
        });

        const initialState = battleGame.getState();
        if (battleHeroSelect) {
            battleHeroSelect.textContent = "";
            initialState.heroes.forEach(function (h, idx) {
                const opt = document.createElement("option");
                opt.value = String(idx);
                opt.textContent = `${h.name} (${h.characterClass} Lvl ${h.level})`;
                battleHeroSelect.appendChild(opt);
            });
            battleHeroSelect.addEventListener("change", function () {
                const chosen = parseInt(battleHeroSelect.value, 10);
                if (Number.isFinite(chosen)) {
                    battleGame.selectHero(chosen);
                }
            });
        }

        document.querySelectorAll("[data-battle-action]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                const action = btn.getAttribute("data-battle-action");
                if (action && battleGame) {
                    battleGame.performAction(action);
                }
            });
        });

        if (battleContinueBtn) {
            battleContinueBtn.addEventListener("click", function () {
                const st = battleGame.getState();
                if (st.battleOutcome === "victory") {
                    battleGame.nextWave();
                } else if (st.battleOutcome === "defeat") {
                    battleGame.reviveHero();
                }
            });
        }

        document.addEventListener("keydown", function (event) {
            const tag = event.target && event.target.tagName;
            if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
                return;
            }
            const keyMap = {
                "1": "melee",
                "2": "spell",
                "3": "guard",
                "4": "potion",
                "5": "smite"
            };
            if (keyMap[event.key] && battleGame) {
                battleGame.performAction(keyMap[event.key]);
            }
        });
    }

    if (restartAutoplayBtn) {
        restartAutoplayBtn.addEventListener("click", function () {
            startAutoPlayJob();
        });
    }

    if (turnsPerHourSelect && bootstrapData.defaultTurnsPerHour) {
        const defStr = String(bootstrapData.defaultTurnsPerHour);
        if (Array.from(turnsPerHourSelect.options).some((o) => o.value === defStr)) {
            turnsPerHourSelect.value = defStr;
        }
    }

    // Automatically begin the in-memory AI playthrough & PDF creation on page load
    startAutoPlayJob();
})();
