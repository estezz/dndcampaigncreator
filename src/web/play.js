(function () {
    "use strict";

    const campaignId = document.body.getAttribute("data-campaign-id");
    const globalErrorEl = document.getElementById("playGlobalError");
    const characterSelectScreen = document.getElementById("characterSelectScreen");
    const characterSelectGrid = document.getElementById("characterSelectGrid");
    const beginAdventureBtn = document.getElementById("beginAdventureBtn");
    const cancelSwitchBtn = document.getElementById("cancelSwitchBtn");
    const startAdventureStatus = document.getElementById("startAdventureStatus");
    const switchCharacterBtn = document.getElementById("switchCharacterBtn");
    const playWorkspace = document.getElementById("playWorkspace");

    const activeHeroContent = document.getElementById("activeHeroContent");
    const abilityButtonsGrid = document.getElementById("abilityButtonsGrid");
    const attacksSpellsQuickList = document.getElementById("attacksSpellsQuickList");
    const quickRollAdvantage = document.getElementById("quickRollAdvantage");
    const companionsList = document.getElementById("companionsList");

    const activeStepTitle = document.getElementById("activeStepTitle");
    const readAloudControls = document.getElementById("readAloudControls");
    const readLatestBtn = document.getElementById("readLatestBtn");
    const autoReadToggle = document.getElementById("autoReadToggle");
    const voiceSelect = document.getElementById("voiceSelect");
    const chronicleFeed = document.getElementById("chronicleFeed");
    const pendingCheckBanner = document.getElementById("pendingCheckBanner");
    const pendingCheckLabel = document.getElementById("pendingCheckLabel");
    const pendingCheckReason = document.getElementById("pendingCheckReason");
    const rollPendingCheckBtn = document.getElementById("rollPendingCheckBtn");
    const suggestedActionsBar = document.getElementById("suggestedActionsBar");
    const attachedRollBar = document.getElementById("attachedRollBar");
    const attachedRollText = document.getElementById("attachedRollText");
    const clearAttachedRollBtn = document.getElementById("clearAttachedRollBtn");
    const playerActionForm = document.getElementById("playerActionForm");
    const playerActionInput = document.getElementById("playerActionInput");
    const sendActionBtn = document.getElementById("sendActionBtn");
    const dmThinkingStatus = document.getElementById("dmThinkingStatus");

    const combatRoundLabel = document.getElementById("combatRoundLabel");
    const startCombatBtn = document.getElementById("startCombatBtn");
    const nextTurnBtn = document.getElementById("nextTurnBtn");
    const endCombatBtn = document.getElementById("endCombatBtn");
    const campaignMonsterSelect = document.getElementById("campaignMonsterSelect");
    const addCampaignMonsterBtn = document.getElementById("addCampaignMonsterBtn");
    const customCombName = document.getElementById("customCombName");
    const customCombHp = document.getElementById("customCombHp");
    const customCombAc = document.getElementById("customCombAc");
    const customCombInit = document.getElementById("customCombInit");
    const addCustomCombBtn = document.getElementById("addCustomCombBtn");
    const combatantsList = document.getElementById("combatantsList");

    const plotProgressList = document.getElementById("plotProgressList");
    const customDiceForm = document.getElementById("customDiceForm");
    const customDiceExpr = document.getElementById("customDiceExpr");
    const customDiceAdv = document.getElementById("customDiceAdv");
    const latestRollDisplay = document.getElementById("latestRollDisplay");
    const diceHistoryList = document.getElementById("diceHistoryList");
    const sessionNotesInput = document.getElementById("sessionNotesInput");
    const saveNotesBtn = document.getElementById("saveNotesBtn");
    const notesSavedIndicator = document.getElementById("notesSavedIndicator");
    const campaignReferenceContent = document.getElementById("campaignReferenceContent");
    const open5eSearchForm = document.getElementById("open5eSearchForm");
    const open5eSearchInput = document.getElementById("open5eSearchInput");
    const open5eCategorySelect = document.getElementById("open5eCategorySelect");
    const open5eSearchBtn = document.getElementById("open5eSearchBtn");
    const open5eStatus = document.getElementById("open5eStatus");
    const open5eResults = document.getElementById("open5eResults");
    const diceRollOverlay = document.getElementById("diceRollOverlay");
    const diceRollTray = document.getElementById("diceRollTray");
    const diceOverlayLabel = document.getElementById("diceOverlayLabel");
    const diceOverlayModeBadge = document.getElementById("diceOverlayModeBadge");
    const playDiceCanvas = document.getElementById("playDiceCanvas");
    const diceOverlayResult = document.getElementById("diceOverlayResult");
    const diceOverlayTotal = document.getElementById("diceOverlayTotal");
    const diceOverlayBreakdown = document.getElementById("diceOverlayBreakdown");
    const sceneLightboxOverlay = document.getElementById("sceneLightboxOverlay");
    const sceneLightboxImg = document.getElementById("sceneLightboxImg");
    const sceneLightboxCaption = document.getElementById("sceneLightboxCaption");
    const sceneLightboxPrompt = document.getElementById("sceneLightboxPrompt");
    const sceneLightboxCloseBtn = document.getElementById("sceneLightboxCloseBtn");

    const COMMON_CONDITIONS = [
        "Poisoned",
        "Prone",
        "Restrained",
        "Frightened",
        "Blinded",
        "Stunned",
        "Invisible",
        "Concentrating"
    ];

    let campaignData = null;
    let playState = null;
    let selectedCharIndex = 0;
    let attachedRoll = null;
    let isBusy = false;

    // Text-to-Speech (Read Aloud) state
    const TTS_STORAGE_AUTO_KEY = "dnd_play_auto_read";
    const TTS_STORAGE_VOICE_KEY = "dnd_play_voice_uri";
    const ttsSupported =
        typeof window !== "undefined" &&
        "speechSynthesis" in window &&
        typeof window.SpeechSynthesisUtterance === "function";
    let availableVoices = [];
    let speakingMessageKey = null;
    let speechRunToken = 0;

    // 3D Polyhedral Dice Roll Tray Animator
    const playDiceAnimator =
        playDiceCanvas && typeof window.PlayDiceTrayAnimator === "function"
            ? new window.PlayDiceTrayAnimator(playDiceCanvas)
            : null;
    let diceOverlayHideTimer = null;

    function hideDiceOverlay() {
        if (diceOverlayHideTimer) {
            clearTimeout(diceOverlayHideTimer);
            diceOverlayHideTimer = null;
        }
        if (playDiceAnimator) {
            playDiceAnimator.stop(false);
        }
        if (diceRollOverlay) {
            diceRollOverlay.classList.remove("is-visible");
            diceRollOverlay.style.display = "none";
        }
    }

    function animateDiceRoll(rollObj) {
        if (!rollObj || !diceRollOverlay || !playDiceAnimator) {
            return Promise.resolve();
        }
        if (diceOverlayHideTimer) {
            clearTimeout(diceOverlayHideTimer);
            diceOverlayHideTimer = null;
        }

        if (diceOverlayLabel) {
            diceOverlayLabel.textContent = `${rollObj.label || rollObj.expression} (${rollObj.expression})`;
        }
        if (diceOverlayModeBadge) {
            if (rollObj.advantage === "advantage") {
                diceOverlayModeBadge.textContent = "Advantage";
                diceOverlayModeBadge.className = "dice-overlay-mode-badge is-adv";
                diceOverlayModeBadge.style.display = "inline-block";
            } else if (rollObj.advantage === "disadvantage") {
                diceOverlayModeBadge.textContent = "Disadvantage";
                diceOverlayModeBadge.className = "dice-overlay-mode-badge is-disadv";
                diceOverlayModeBadge.style.display = "inline-block";
            } else {
                diceOverlayModeBadge.style.display = "none";
            }
        }
        if (diceRollTray) {
            diceRollTray.classList.remove("is-nat20", "is-nat1");
        }
        if (diceOverlayResult) {
            diceOverlayResult.classList.remove("is-revealed");
        }
        if (diceOverlayTotal) {
            diceOverlayTotal.textContent = "...";
        }
        if (diceOverlayBreakdown) {
            diceOverlayBreakdown.textContent = "Rolling...";
        }

        diceRollOverlay.style.display = "flex";
        // Force layout before applying fade-in class
        void diceRollOverlay.offsetWidth;
        diceRollOverlay.classList.add("is-visible");

        const revealResult = function () {
            const natTag = rollObj.isNat20
                ? " — NATURAL 20!"
                : rollObj.isNat1
                ? " — NATURAL 1!"
                : "";
            if (diceOverlayTotal) {
                diceOverlayTotal.textContent = `${rollObj.total}${natTag}`;
            }
            const rollsTxt = `[${(rollObj.rolls || []).join(", ")}]`;
            const dropTxt =
                rollObj.dropped && rollObj.dropped.length
                    ? ` (dropped ${rollObj.dropped.join(", ")})`
                    : "";
            const modTxt = rollObj.modifier ? ` ${formatSigned(rollObj.modifier)}` : "";
            if (diceOverlayBreakdown) {
                diceOverlayBreakdown.textContent = `${rollObj.expression}: ${rollsTxt}${dropTxt}${modTxt}`;
            }
            if (diceRollTray) {
                diceRollTray.classList.toggle("is-nat20", Boolean(rollObj.isNat20));
                diceRollTray.classList.toggle("is-nat1", Boolean(rollObj.isNat1));
            }
            if (diceOverlayResult) {
                diceOverlayResult.classList.add("is-revealed");
            }
            const lingerMs = rollObj.isNat20 || rollObj.isNat1 ? 1850 : 1350;
            diceOverlayHideTimer = setTimeout(hideDiceOverlay, lingerMs);
        };

        return playDiceAnimator.roll(rollObj, { onSettled: revealResult });
    }

    if (diceRollOverlay) {
        diceRollOverlay.addEventListener("click", function () {
            if (playDiceAnimator && !playDiceAnimator.settled) {
                playDiceAnimator.skipToSettled();
            } else {
                hideDiceOverlay();
            }
        });
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && diceRollOverlay.style.display === "flex") {
                hideDiceOverlay();
            }
        });
    }

    function openSceneLightbox(sceneImage) {
        if (!sceneLightboxOverlay || !sceneLightboxImg || !sceneImage || !sceneImage.url) {
            return;
        }
        sceneLightboxImg.src = sceneImage.url;
        sceneLightboxImg.alt = sceneImage.caption || sceneImage.prompt || "Current campaign scene";
        if (sceneLightboxCaption) {
            sceneLightboxCaption.textContent = sceneImage.caption || "Current Scene";
        }
        if (sceneLightboxPrompt) {
            sceneLightboxPrompt.textContent = sceneImage.prompt || "";
            sceneLightboxPrompt.style.display = sceneImage.prompt ? "block" : "none";
        }
        sceneLightboxOverlay.style.display = "flex";
    }

    function closeSceneLightbox() {
        if (!sceneLightboxOverlay) {
            return;
        }
        sceneLightboxOverlay.style.display = "none";
        if (sceneLightboxImg) {
            sceneLightboxImg.src = "";
        }
    }

    if (sceneLightboxCloseBtn) {
        sceneLightboxCloseBtn.addEventListener("click", closeSceneLightbox);
    }
    if (sceneLightboxOverlay) {
        sceneLightboxOverlay.addEventListener("click", function (event) {
            if (event.target === sceneLightboxOverlay) {
                closeSceneLightbox();
            }
        });
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && sceneLightboxOverlay.style.display === "flex") {
                closeSceneLightbox();
            }
        });
    }

    function buildMessageSpeechText(msg) {
        if (!msg) {
            return "";
        }
        const parts = [];
        const mainText = String(msg.content || "")
            .replace(/[*_`#]/g, "")
            .replace(/\s+/g, " ")
            .trim();
        if (mainText) {
            parts.push(mainText);
        }
        if (Array.isArray(msg.companionLines)) {
            msg.companionLines.forEach(function (cl) {
                const name = String((cl && cl.name) || "").trim();
                const text = String((cl && cl.text) || "")
                    .replace(/[*_`#]/g, "")
                    .replace(/\s+/g, " ")
                    .trim();
                if (name && text) {
                    parts.push(`${name}. ${text}`);
                } else if (text) {
                    parts.push(text);
                }
            });
        }
        return parts.join(" ");
    }

    function splitTextIntoSpeechChunks(text, maxLen) {
        const limit = maxLen || 220;
        const cleaned = String(text || "").replace(/\s+/g, " ").trim();
        if (!cleaned) {
            return [];
        }
        const sentences = cleaned.match(/[^.!?]+[.!?]+(?:\s|$)|[^.!?]+$/g) || [cleaned];
        const chunks = [];
        let buffer = "";
        sentences.forEach(function (sentence) {
            const s = sentence.trim();
            if (!s) {
                return;
            }
            if (buffer && (buffer.length + s.length + 1) > limit) {
                chunks.push(buffer);
                buffer = s;
            } else {
                buffer = buffer ? `${buffer} ${s}` : s;
            }
        });
        if (buffer) {
            chunks.push(buffer);
        }
        return chunks;
    }

    function updateReadAloudUiState() {
        const isSpeaking = speakingMessageKey !== null;
        if (readLatestBtn) {
            readLatestBtn.textContent = isSpeaking ? "⏹ Stop" : "🔊 Read Aloud";
            readLatestBtn.classList.toggle("is-speaking", isSpeaking);
        }
        document.querySelectorAll(".msg-card").forEach(function (card) {
            const key = card.getAttribute("data-msg-key");
            const active = Boolean(speakingMessageKey && key === speakingMessageKey);
            card.classList.toggle("is-speaking", active);
            const btn = card.querySelector(".msg-read-btn");
            if (btn) {
                btn.textContent = active ? "⏹ Stop" : "🔊 Read";
                btn.setAttribute("aria-pressed", active ? "true" : "false");
                btn.classList.toggle("is-speaking", active);
            }
        });
    }

    function stopReading() {
        speechRunToken += 1;
        speakingMessageKey = null;
        if (ttsSupported) {
            try {
                window.speechSynthesis.cancel();
            } catch (_err) {
                // Ignore synthesis cancel errors
            }
        }
        updateReadAloudUiState();
    }

    function getSelectedVoice() {
        if (!availableVoices.length) {
            return null;
        }
        const selectedUri = voiceSelect ? voiceSelect.value : "";
        if (selectedUri) {
            const exact = availableVoices.find(function (v) {
                return v.voiceURI === selectedUri;
            });
            if (exact) {
                return exact;
            }
        }
        return (
            availableVoices.find(function (v) {
                return /^en/i.test(v.lang) && /natural|google|samantha|daniel|aria|guy/i.test(v.name);
            }) ||
            availableVoices.find(function (v) {
                return /^en/i.test(v.lang);
            }) ||
            availableVoices[0]
        );
    }

    function speakMessage(msg, messageKey) {
        if (!ttsSupported) {
            showError("Your browser does not support text-to-speech read aloud.");
            return;
        }
        const key = String(messageKey || (msg && msg.id) || "latest");
        if (speakingMessageKey === key) {
            stopReading();
            return;
        }
        const fullText = buildMessageSpeechText(msg);
        const chunks = splitTextIntoSpeechChunks(fullText, 220);
        if (!chunks.length) {
            return;
        }

        stopReading();
        const token = speechRunToken;
        speakingMessageKey = key;
        updateReadAloudUiState();

        const chosenVoice = getSelectedVoice();
        let idx = 0;

        function speakNextChunk() {
            if (token !== speechRunToken) {
                return;
            }
            if (idx >= chunks.length) {
                speakingMessageKey = null;
                updateReadAloudUiState();
                return;
            }
            const utterance = new window.SpeechSynthesisUtterance(chunks[idx]);
            if (chosenVoice) {
                utterance.voice = chosenVoice;
                utterance.lang = chosenVoice.lang;
            }
            utterance.rate = 0.98;
            utterance.pitch = 1.0;
            utterance.onend = function () {
                if (token !== speechRunToken) {
                    return;
                }
                idx += 1;
                speakNextChunk();
            };
            utterance.onerror = function () {
                if (token !== speechRunToken) {
                    return;
                }
                speakingMessageKey = null;
                updateReadAloudUiState();
            };
            window.speechSynthesis.speak(utterance);
        }

        speakNextChunk();
    }

    function getLatestDmMessage() {
        const messages = (playState && playState.messages) || [];
        for (let i = messages.length - 1; i >= 0; i -= 1) {
            if (messages[i] && messages[i].role === "dm") {
                return { msg: messages[i], key: messages[i].id || `msg-${i}` };
            }
        }
        if (messages.length) {
            const lastIdx = messages.length - 1;
            return { msg: messages[lastIdx], key: messages[lastIdx].id || `msg-${lastIdx}` };
        }
        return null;
    }

    function initReadAloudControls() {
        if (!ttsSupported) {
            if (readAloudControls) {
                readAloudControls.style.display = "none";
            }
            return;
        }

        if (autoReadToggle) {
            try {
                autoReadToggle.checked = window.localStorage.getItem(TTS_STORAGE_AUTO_KEY) === "1";
            } catch (_err) {
                autoReadToggle.checked = false;
            }
            autoReadToggle.addEventListener("change", function () {
                try {
                    window.localStorage.setItem(
                        TTS_STORAGE_AUTO_KEY,
                        autoReadToggle.checked ? "1" : "0"
                    );
                } catch (_err) {
                    // Ignore storage errors
                }
            });
        }

        function refreshVoices() {
            const voices = window.speechSynthesis.getVoices() || [];
            if (!voices.length || !voiceSelect) {
                return;
            }
            const enVoices = voices.filter(function (v) {
                return /^en/i.test(v.lang);
            });
            availableVoices = enVoices.length ? enVoices : voices;

            let savedUri = "";
            try {
                savedUri = window.localStorage.getItem(TTS_STORAGE_VOICE_KEY) || "";
            } catch (_err) {
                savedUri = "";
            }

            voiceSelect.textContent = "";
            availableVoices.slice(0, 20).forEach(function (v) {
                const opt = document.createElement("option");
                opt.value = v.voiceURI;
                opt.textContent = v.name;
                voiceSelect.appendChild(opt);
            });

            if (
                savedUri &&
                availableVoices.some(function (v) {
                    return v.voiceURI === savedUri;
                })
            ) {
                voiceSelect.value = savedUri;
            } else {
                const preferred = getSelectedVoice();
                if (preferred) {
                    voiceSelect.value = preferred.voiceURI;
                }
            }
            voiceSelect.style.display = "inline-block";
        }

        refreshVoices();
        if ("onvoiceschanged" in window.speechSynthesis) {
            window.speechSynthesis.onvoiceschanged = refreshVoices;
        }

        if (voiceSelect) {
            voiceSelect.addEventListener("change", function () {
                try {
                    window.localStorage.setItem(TTS_STORAGE_VOICE_KEY, voiceSelect.value);
                } catch (_err) {
                    // Ignore storage errors
                }
            });
        }

        if (readLatestBtn) {
            readLatestBtn.addEventListener("click", function () {
                if (speakingMessageKey !== null) {
                    stopReading();
                    return;
                }
                const latest = getLatestDmMessage();
                if (latest) {
                    speakMessage(latest.msg, latest.key);
                }
            });
        }

        window.addEventListener("beforeunload", stopReading);
    }

    function showError(message) {
        globalErrorEl.textContent = message;
        globalErrorEl.style.display = "block";
    }

    function clearError() {
        globalErrorEl.textContent = "";
        globalErrorEl.style.display = "none";
    }

    function stripHtml(raw) {
        if (!raw || typeof raw !== "string") {
            return "";
        }
        const tmp = document.createElement("div");
        tmp.innerHTML = raw;
        return (tmp.textContent || tmp.innerText || "").replace(/\s+/g, " ").trim();
    }

    function abilityMod(score) {
        const num = Number.parseInt(score, 10);
        if (Number.isNaN(num)) {
            return 0;
        }
        return Math.floor((num - 10) / 2);
    }

    function formatSigned(val) {
        const num = Number.parseInt(val, 10) || 0;
        return num >= 0 ? `+${num}` : `${num}`;
    }

    function getCharacterThumbnailUrl(characterName, role) {
        const target = String(characterName || "").trim().toLowerCase();
        const pcs = (campaignData && campaignData.playerCharacters) || [];
        const npcs = (campaignData && campaignData.mainCharacters) || [];
        const party = (playState && playState.partyState) || [];

        function matchByName(list, urlGetter) {
            if (!target) {
                return "";
            }
            // Exact case-insensitive match first
            for (let i = 0; i < list.length; i += 1) {
                const entry = list[i];
                if (!entry || !entry.name) {
                    continue;
                }
                const entryName = String(entry.name).trim().toLowerCase();
                if (entryName === target) {
                    const url = urlGetter(entry);
                    if (url) {
                        return url;
                    }
                }
            }
            // First-name / partial match (e.g. "Lyra" -> "Lyra Moonwhisper")
            for (let i = 0; i < list.length; i += 1) {
                const entry = list[i];
                if (!entry || !entry.name) {
                    continue;
                }
                const entryName = String(entry.name).trim().toLowerCase();
                const firstWord = entryName.split(/\s+/)[0];
                if (firstWord && (firstWord === target || target.split(/\s+/)[0] === firstWord)) {
                    const url = urlGetter(entry);
                    if (url) {
                        return url;
                    }
                }
            }
            return "";
        }

        const fromPcs = matchByName(pcs, function (pc) {
            return (pc.image && pc.image.url) || "";
        });
        if (fromPcs) {
            return fromPcs;
        }

        const fromNpcs = matchByName(npcs, function (npc) {
            return (npc.image && npc.image.url) || "";
        });
        if (fromNpcs) {
            return fromNpcs;
        }

        const fromParty = matchByName(party, function (m) {
            return m.imageUrl || "";
        });
        if (fromParty) {
            return fromParty;
        }

        if (role === "player") {
            const heroIdx = playState ? playState.playerCharacterIndex : 0;
            const heroSheet = pcs[heroIdx];
            if (heroSheet && heroSheet.image && heroSheet.image.url) {
                return heroSheet.image.url;
            }
            const heroState = party[heroIdx];
            if (heroState && heroState.imageUrl) {
                return heroState.imageUrl;
            }
        }
        return "";
    }

    function createCharacterAvatarElement(characterName, role, sizeClass) {
        const url = getCharacterThumbnailUrl(characterName, role);
        const initial = (String(characterName || "?").trim().charAt(0) || "?").toUpperCase();

        function makeFallback() {
            const fb = document.createElement("span");
            fb.className = `${sizeClass} ${sizeClass}-fallback`;
            fb.textContent = initial;
            fb.setAttribute("aria-hidden", "true");
            return fb;
        }

        if (!url) {
            return makeFallback();
        }

        const img = document.createElement("img");
        img.className = sizeClass;
        img.src = url;
        img.alt = characterName ? `${characterName} portrait` : "Character portrait";
        img.loading = "lazy";
        img.addEventListener("error", function () {
            if (img.parentNode) {
                img.parentNode.replaceChild(makeFallback(), img);
            }
        });
        return img;
    }

    async function apiJson(url, options) {
        const resp = await fetch(url, {
            headers: {
                "Content-Type": "application/json",
                Accept: "application/json"
            },
            ...options
        });
        const text = await resp.text();
        let data = {};
        try {
            data = text ? JSON.parse(text) : {};
        } catch (_err) {
            data = { error: text || `Request failed (${resp.status})` };
        }
        if (!resp.ok) {
            throw new Error(data.error || `Request failed (${resp.status})`);
        }
        return data;
    }

    function setAttachedRoll(rollObj) {
        attachedRoll = rollObj;
        if (!rollObj) {
            attachedRollBar.style.display = "none";
            attachedRollText.textContent = "";
            return;
        }
        const natNote = rollObj.isNat20 ? " (NAT 20!)" : rollObj.isNat1 ? " (NAT 1!)" : "";
        const ruleNote =
            Array.isArray(rollObj.ruleNotes) && rollObj.ruleNotes.length
                ? ` • ${rollObj.ruleNotes[0]}`
                : "";
        attachedRollText.textContent = `Attached Roll — ${rollObj.label}: ${rollObj.expression} = ${rollObj.total}${natNote}${ruleNote}`;
        attachedRollBar.style.display = "flex";
    }

    function renderCharacterPicker() {
        const pcs = (campaignData && campaignData.playerCharacters) || [];
        characterSelectGrid.textContent = "";
        if (!pcs.length) {
            const p = document.createElement("p");
            p.className = "empty-hint";
            p.textContent = "This campaign has no player character sheets yet. Open the campaign to generate character sheets first.";
            characterSelectGrid.appendChild(p);
            beginAdventureBtn.disabled = true;
            return;
        }

        if (selectedCharIndex < 0 || selectedCharIndex >= pcs.length) {
            selectedCharIndex = 0;
        }
        beginAdventureBtn.disabled = false;
        cancelSwitchBtn.style.display = playState ? "inline-block" : "none";

        pcs.forEach(function (pc, idx) {
            const card = document.createElement("button");
            card.type = "button";
            card.className = "char-option-card" + (idx === selectedCharIndex ? " selected" : "");
            card.addEventListener("click", function () {
                selectedCharIndex = idx;
                renderCharacterPicker();
            });

            const top = document.createElement("div");
            top.className = "char-option-top";
            if (pc.image && pc.image.url) {
                const img = document.createElement("img");
                img.className = "char-option-avatar";
                img.src = pc.image.url;
                img.alt = pc.name || "Character portrait";
                top.appendChild(img);
            }
            const titleWrap = document.createElement("div");
            const nameEl = document.createElement("h3");
            nameEl.className = "char-option-name";
            nameEl.textContent = pc.name || `Hero ${idx + 1}`;
            const metaEl = document.createElement("p");
            metaEl.className = "char-option-meta";
            metaEl.textContent = `${pc.race || "Human"} ${pc.characterClass || "Adventurer"} • Lvl ${pc.level || 1}`;
            titleWrap.appendChild(nameEl);
            titleWrap.appendChild(metaEl);
            top.appendChild(titleWrap);
            card.appendChild(top);

            const stats = pc.stats || {};
            const statsRow = document.createElement("div");
            statsRow.className = "char-option-stats";
            [
                `HP ${stats.HP || 12}`,
                `AC ${stats.AC || 10}`,
                `Init ${formatSigned(stats.Initiative || 0)}`
            ].forEach(function (label) {
                const pill = document.createElement("span");
                pill.className = "char-stat-pill";
                pill.textContent = label;
                statsRow.appendChild(pill);
            });
            card.appendChild(statsRow);

            if (pc.description) {
                const desc = document.createElement("p");
                desc.className = "char-option-desc";
                desc.textContent = stripHtml(pc.description);
                card.appendChild(desc);
            }

            characterSelectGrid.appendChild(card);
        });
    }

    function showCharacterPicker() {
        clearError();
        if (playState && typeof playState.playerCharacterIndex === "number") {
            selectedCharIndex = playState.playerCharacterIndex;
        }
        renderCharacterPicker();
        playWorkspace.style.display = "none";
        characterSelectScreen.style.display = "flex";
    }

    function showWorkspace() {
        characterSelectScreen.style.display = "none";
        playWorkspace.style.display = "grid";
        renderAll();
    }

    function renderActiveHero() {
        const party = (playState && playState.partyState) || [];
        const heroIdx = playState ? playState.playerCharacterIndex : 0;
        const heroState = party[heroIdx];
        const pcs = (campaignData && campaignData.playerCharacters) || [];
        const heroSheet = pcs[heroIdx] || {};
        const stats = heroSheet.stats || {};

        activeHeroContent.textContent = "";
        if (!heroState) {
            return;
        }

        const header = document.createElement("div");
        header.className = "hero-header-row";
        const heroThumbUrl = getCharacterThumbnailUrl(heroState.name, "player");
        if (heroThumbUrl) {
            const img = document.createElement("img");
            img.className = "hero-portrait";
            img.src = heroThumbUrl;
            img.alt = heroState.name;
            header.appendChild(img);
        }
        const info = document.createElement("div");
        const nameEl = document.createElement("h3");
        nameEl.className = "hero-name";
        nameEl.textContent = heroState.name;
        const subEl = document.createElement("p");
        subEl.className = "hero-sub";
        subEl.textContent = `${heroState.race} ${heroState.characterClass} • Level ${heroState.level}`;
        info.appendChild(nameEl);
        info.appendChild(subEl);
        header.appendChild(info);
        activeHeroContent.appendChild(header);

        const vitals = document.createElement("div");
        vitals.className = "vitals-strip";
        [
            ["AC", heroState.ac],
            ["Init", formatSigned(heroState.initiativeMod)],
            ["Speed", `${stats.Speed || 30} ft`]
        ].forEach(function (pair) {
            const chip = document.createElement("div");
            chip.className = "vital-chip";
            const lbl = document.createElement("span");
            lbl.className = "vital-chip-label";
            lbl.textContent = pair[0];
            const val = document.createElement("span");
            val.className = "vital-chip-val";
            val.textContent = String(pair[1]);
            chip.appendChild(lbl);
            chip.appendChild(val);
            vitals.appendChild(chip);
        });
        activeHeroContent.appendChild(vitals);

        // HP bar & adjust buttons
        const hpWrap = document.createElement("div");
        hpWrap.className = "hp-bar-wrap";
        const hpHead = document.createElement("div");
        hpHead.className = "hp-bar-header";
        const hpLbl = document.createElement("span");
        hpLbl.textContent = "Hit Points";
        const hpNums = document.createElement("span");
        hpNums.textContent = `${heroState.hp} / ${heroState.maxHp}`;
        hpHead.appendChild(hpLbl);
        hpHead.appendChild(hpNums);
        hpWrap.appendChild(hpHead);

        const track = document.createElement("div");
        track.className = "hp-bar-track";
        const fill = document.createElement("div");
        const pct = Math.max(0, Math.min(100, Math.round((heroState.hp / Math.max(1, heroState.maxHp)) * 100)));
        fill.className = "hp-bar-fill" + (pct <= 25 ? " hp-low" : pct <= 55 ? " hp-mid" : "");
        fill.style.width = `${pct}%`;
        track.appendChild(fill);
        hpWrap.appendChild(track);

        const hpBtns = document.createElement("div");
        hpBtns.className = "hp-adjust-row";
        [[-5, "-5"], [-1, "-1"], [1, "+1"], [5, "+5"]].forEach(function (item) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "mini-btn";
            btn.textContent = item[1];
            btn.addEventListener("click", function () {
                sendTabletop("updatePartyHp", { memberIndex: heroIdx, delta: item[0] });
            });
            hpBtns.appendChild(btn);
        });
        hpWrap.appendChild(hpBtns);
        activeHeroContent.appendChild(hpWrap);

        // Short Rest / Long Rest + Hit Dice (Open5e 5e SRD)
        const hd = heroState.hitDice || { die: 8, max: heroState.level || 1, remaining: heroState.level || 1 };
        const restRow = document.createElement("div");
        restRow.className = "rest-actions-row";
        const shortRestBtn = document.createElement("button");
        shortRestBtn.type = "button";
        shortRestBtn.className = "mini-btn rest-btn";
        shortRestBtn.title = "5e Short Rest: spend 1 Hit Die + CON mod and recharge Warlock Pact slots";
        shortRestBtn.textContent = `Short Rest (d${hd.die}: ${hd.remaining}/${hd.max})`;
        shortRestBtn.addEventListener("click", function () {
            sendTabletop("shortRest", { memberIndex: heroIdx, spendHitDie: true });
        });
        const longRestBtn = document.createElement("button");
        longRestBtn.type = "button";
        longRestBtn.className = "mini-btn rest-btn rest-btn-long";
        longRestBtn.title = "5e Long Rest: restore full party HP, all spell slots, and half Hit Dice";
        longRestBtn.textContent = "Long Rest";
        longRestBtn.addEventListener("click", function () {
            sendTabletop("longRest", {});
        });
        restRow.appendChild(shortRestBtn);
        restRow.appendChild(longRestBtn);
        activeHeroContent.appendChild(restRow);

        // Death Saving Throws tracker when hero is at 0 HP
        if ((heroState.hp || 0) <= 0) {
            const ds = heroState.deathSaves || { successes: 0, failures: 0, stable: false };
            const dsBox = document.createElement("div");
            dsBox.className = "death-saves-box";
            const dsHead = document.createElement("div");
            dsHead.className = "death-saves-header";
            const dsTitle = document.createElement("strong");
            dsTitle.textContent = ds.stable ? "Death Saves — Stabilized" : "Death Saving Throws (0 HP)";
            dsHead.appendChild(dsTitle);
            if (!ds.stable && (ds.failures || 0) < 3) {
                const rollDsBtn = document.createElement("button");
                rollDsBtn.type = "button";
                rollDsBtn.className = "mini-btn mini-btn-danger";
                rollDsBtn.textContent = "Roll Death Save";
                rollDsBtn.addEventListener("click", function () {
                    sendTabletop("rollDeathSave", { memberIndex: heroIdx });
                });
                dsHead.appendChild(rollDsBtn);
            }
            const dsCounts = document.createElement("div");
            dsCounts.className = "death-saves-counts";
            dsCounts.textContent = `Successes: ${ds.successes || 0}/3  •  Failures: ${ds.failures || 0}/3`;
            dsBox.appendChild(dsHead);
            dsBox.appendChild(dsCounts);
            activeHeroContent.appendChild(dsBox);
        }

        // Active Concentration badge
        if (heroState.concentration && heroState.concentration.spell) {
            const concWrap = document.createElement("div");
            concWrap.className = "concentration-bar";
            const concTxt = document.createElement("span");
            concTxt.textContent = `✦ Concentrating: ${heroState.concentration.spell}`;
            const dropBtn = document.createElement("button");
            dropBtn.type = "button";
            dropBtn.className = "concentration-drop-btn";
            dropBtn.title = "Drop concentration";
            dropBtn.textContent = "×";
            dropBtn.addEventListener("click", function () {
                sendTabletop("clearConcentration", { memberIndex: heroIdx });
            });
            concWrap.appendChild(concTxt);
            concWrap.appendChild(dropBtn);
            activeHeroContent.appendChild(concWrap);
        }

        // Live 5e Spell Slots & Pact Magic Tracker
        const spellSlots = heroState.spellSlots || {};
        const slotLevels = Object.keys(spellSlots).sort(function (a, b) {
            return Number.parseInt(a, 10) - Number.parseInt(b, 10);
        });
        const pactSlots = heroState.pactSlots;
        if (slotLevels.length || (pactSlots && pactSlots.max > 0)) {
            const slotsBox = document.createElement("div");
            slotsBox.className = "live-spell-slots";
            const slotsHead = document.createElement("div");
            slotsHead.className = "live-slots-header";
            const sTitle = document.createElement("span");
            sTitle.textContent = "Spell Slots (5e)";
            slotsHead.appendChild(sTitle);
            if (heroState.spellSaveDC) {
                const sMeta = document.createElement("span");
                sMeta.className = "live-slots-meta";
                sMeta.textContent = `DC ${heroState.spellSaveDC} • ${formatSigned(heroState.spellAttackBonus || 0)}`;
                slotsHead.appendChild(sMeta);
            }
            slotsBox.appendChild(slotsHead);

            slotLevels.forEach(function (lvlKey) {
                const entry = spellSlots[lvlKey];
                if (!entry || !entry.max) {
                    return;
                }
                const row = document.createElement("div");
                row.className = "live-slot-row";
                const lbl = document.createElement("span");
                lbl.className = "live-slot-lvl";
                lbl.textContent = `Lvl ${lvlKey}`;
                row.appendChild(lbl);

                const pips = document.createElement("div");
                pips.className = "live-slot-pips";
                for (let i = 0; i < entry.max; i += 1) {
                    const isUsed = i < (entry.used || 0);
                    const pip = document.createElement("button");
                    pip.type = "button";
                    pip.className = "live-slot-pip" + (isUsed ? " is-used" : "");
                    pip.title = isUsed
                        ? `Click to restore a level-${lvlKey} slot`
                        : `Click to expend a level-${lvlKey} slot`;
                    pip.setAttribute("aria-pressed", isUsed ? "true" : "false");
                    pip.addEventListener("click", function () {
                        sendTabletop("toggleSpellSlot", {
                            memberIndex: heroIdx,
                            slotType: "standard",
                            spellLevel: Number.parseInt(lvlKey, 10),
                            delta: isUsed ? -1 : 1
                        });
                    });
                    pips.appendChild(pip);
                }
                row.appendChild(pips);
                slotsBox.appendChild(row);
            });

            if (pactSlots && pactSlots.max > 0) {
                const row = document.createElement("div");
                row.className = "live-slot-row";
                const lbl = document.createElement("span");
                lbl.className = "live-slot-lvl";
                lbl.textContent = `Pact L${pactSlots.level}`;
                row.appendChild(lbl);

                const pips = document.createElement("div");
                pips.className = "live-slot-pips";
                for (let i = 0; i < pactSlots.max; i += 1) {
                    const isUsed = i < (pactSlots.used || 0);
                    const pip = document.createElement("button");
                    pip.type = "button";
                    pip.className = "live-slot-pip is-pact" + (isUsed ? " is-used" : "");
                    pip.title = isUsed ? "Click to restore a Pact slot" : "Click to expend a Pact slot";
                    pip.addEventListener("click", function () {
                        sendTabletop("toggleSpellSlot", {
                            memberIndex: heroIdx,
                            slotType: "pact",
                            delta: isUsed ? -1 : 1
                        });
                    });
                    pips.appendChild(pip);
                }
                row.appendChild(pips);
                slotsBox.appendChild(row);
            }
            activeHeroContent.appendChild(slotsBox);
        }

        // Conditions
        const condRow = document.createElement("div");
        condRow.className = "conditions-row";
        (heroState.conditions || []).forEach(function (cond) {
            const pill = document.createElement("button");
            pill.type = "button";
            pill.className = "condition-pill";
            pill.title = "Click to remove condition";
            pill.textContent = `${cond} ×`;
            pill.addEventListener("click", function () {
                sendTabletop("toggleCondition", { memberIndex: heroIdx, condition: cond });
            });
            condRow.appendChild(pill);
        });

        const condSelect = document.createElement("select");
        condSelect.className = "mini-select";
        condSelect.setAttribute("aria-label", "Add condition");
        const defaultOpt = document.createElement("option");
        defaultOpt.value = "";
        defaultOpt.textContent = "+ Condition";
        condSelect.appendChild(defaultOpt);
        COMMON_CONDITIONS.forEach(function (c) {
            const opt = document.createElement("option");
            opt.value = c;
            opt.textContent = c;
            condSelect.appendChild(opt);
        });
        condSelect.addEventListener("change", function () {
            if (condSelect.value) {
                sendTabletop("toggleCondition", { memberIndex: heroIdx, condition: condSelect.value });
                condSelect.value = "";
            }
        });
        condRow.appendChild(condSelect);
        activeHeroContent.appendChild(condRow);

        // Quick Ability Check Buttons
        abilityButtonsGrid.textContent = "";
        [
            ["STR", "Strength", stats.Str],
            ["DEX", "Dexterity", stats.Dex],
            ["CON", "Constitution", stats.Con],
            ["INT", "Intelligence", stats.Int],
            ["WIS", "Wisdom", stats.Wis],
            ["CHA", "Charisma", stats.Cha]
        ].forEach(function (ab) {
            const mod = abilityMod(ab[2]);
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "ability-roll-btn";
            btn.title = `Roll ${ab[1]} check (1d20${formatSigned(mod)})`;
            const abbr = document.createElement("span");
            abbr.className = "ability-roll-abbr";
            abbr.textContent = ab[0];
            const modEl = document.createElement("span");
            modEl.className = "ability-roll-mod";
            modEl.textContent = formatSigned(mod);
            btn.appendChild(abbr);
            btn.appendChild(modEl);
            btn.addEventListener("click", async function () {
                const expr = `1d20${formatSigned(mod)}`;
                const roll = await performRoll(expr, quickRollAdvantage.value, `${ab[1]} Check`);
                if (roll) {
                    setAttachedRoll(roll);
                }
            });
            abilityButtonsGrid.appendChild(btn);
        });

        // Quick Attacks & Spells
        attacksSpellsQuickList.textContent = "";
        (heroSheet.attacks || []).slice(0, 4).forEach(function (atk) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "quick-attack-btn";
            const left = document.createElement("span");
            left.textContent = `⚔ ${atk.name}`;
            const right = document.createElement("span");
            right.className = "quick-attack-meta";
            const bonus = Number.parseInt(atk.bonus, 10) || 0;
            right.textContent = `${formatSigned(bonus)} to hit`;
            btn.appendChild(left);
            btn.appendChild(right);
            btn.addEventListener("click", async function () {
                const roll = await performRoll(
                    `1d20${formatSigned(bonus)}`,
                    quickRollAdvantage.value,
                    `${atk.name} Attack`
                );
                if (roll) {
                    setAttachedRoll(roll);
                    if (!playerActionInput.value.trim()) {
                        playerActionInput.value = `I attack with ${atk.name}!`;
                    }
                    playerActionInput.focus();
                }
            });
            attacksSpellsQuickList.appendChild(btn);
        });

        (heroSheet.spells || []).slice(0, 4).forEach(function (sp) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "quick-attack-btn";
            const left = document.createElement("span");
            left.textContent = `✦ ${sp.name}`;
            const right = document.createElement("span");
            right.className = "quick-attack-meta";
            right.textContent = sp.level === 0 ? "Cantrip" : `Lvl ${sp.level}`;
            btn.appendChild(left);
            btn.appendChild(right);
            btn.addEventListener("click", async function () {
                const bonus = Number.parseInt(sp.bonus, 10) || 0;
                if (bonus > 0) {
                    const roll = await performRoll(
                        `1d20${formatSigned(bonus)}`,
                        quickRollAdvantage.value,
                        `Cast ${sp.name}`
                    );
                    if (roll) {
                        setAttachedRoll(roll);
                    }
                }
                playerActionInput.value = `I cast ${sp.name}!`;
                playerActionInput.focus();
            });
            attacksSpellsQuickList.appendChild(btn);
        });
    }

    function renderCompanions() {
        const party = (playState && playState.partyState) || [];
        const companions = party.filter(function (m) {
            return m.role !== "player";
        });
        companionsList.textContent = "";
        if (!companions.length) {
            const p = document.createElement("p");
            p.className = "empty-hint";
            p.textContent = "Solo adventure (no other party members).";
            companionsList.appendChild(p);
            return;
        }

        companions.forEach(function (comp) {
            const card = document.createElement("div");
            card.className = "companion-card";
            const top = document.createElement("div");
            top.className = "companion-top";
            const identity = document.createElement("div");
            identity.className = "companion-identity";
            identity.appendChild(createCharacterAvatarElement(comp.name, "companion", "companion-card-avatar"));
            const name = document.createElement("span");
            name.className = "companion-name";
            name.textContent = comp.name;
            identity.appendChild(name);
            const cls = document.createElement("span");
            cls.className = "companion-class";
            cls.textContent = `${comp.characterClass} • AC ${comp.ac}`;
            top.appendChild(identity);
            top.appendChild(cls);
            card.appendChild(top);

            const hpRow = document.createElement("div");
            hpRow.className = "companion-hp-row";
            const hpTxt = document.createElement("span");
            hpTxt.textContent = `HP ${comp.hp}/${comp.maxHp}`;
            const btns = document.createElement("div");
            btns.className = "hp-adjust-row";
            [[-1, "-1"], [1, "+1"]].forEach(function (pair) {
                const b = document.createElement("button");
                b.type = "button";
                b.className = "mini-btn";
                b.textContent = pair[1];
                b.addEventListener("click", function () {
                    sendTabletop("updatePartyHp", { memberIndex: comp.index, delta: pair[0] });
                });
                btns.appendChild(b);
            });
            hpRow.appendChild(hpTxt);
            hpRow.appendChild(btns);
            card.appendChild(hpRow);
            companionsList.appendChild(card);
        });
    }

    function renderChronicle() {
        const steps = (campaignData && campaignData.mainPlotSteps) || [];
        const activeIdx = playState ? playState.currentStepIndex || 0 : 0;
        const activeStep = steps[activeIdx];
        activeStepTitle.textContent = activeStep
            ? `Step ${activeIdx + 1}: ${activeStep.title}`
            : "Freeform Exploration";

        const messages = (playState && playState.messages) || [];
        chronicleFeed.textContent = "";
        messages.forEach(function (msg, msgIdx) {
            const msgKey = msg.id || `msg-${msgIdx}`;
            const isPlayerMsg = msg.role === "player";
            const card = document.createElement("article");
            card.className = "msg-card " + (isPlayerMsg ? "msg-player" : "msg-dm");
            card.setAttribute("data-msg-key", msgKey);
            if (speakingMessageKey === msgKey) {
                card.classList.add("is-speaking");
            }

            const speakerLabel = msg.speaker || (isPlayerMsg ? "You" : "Dungeon Master");
            const contentContainer = isPlayerMsg ? document.createElement("div") : card;
            if (isPlayerMsg) {
                card.classList.add("msg-has-avatar");
                card.appendChild(createCharacterAvatarElement(speakerLabel, "player", "msg-avatar"));
                contentContainer.className = "msg-main";
                card.appendChild(contentContainer);
            }

            const header = document.createElement("div");
            header.className = "msg-header";
            const speaker = document.createElement("span");
            speaker.className = "msg-speaker";
            speaker.textContent = speakerLabel;
            header.appendChild(speaker);

            if (ttsSupported && buildMessageSpeechText(msg)) {
                const isThisSpeaking = speakingMessageKey === msgKey;
                const readBtn = document.createElement("button");
                readBtn.type = "button";
                readBtn.className = "msg-read-btn" + (isThisSpeaking ? " is-speaking" : "");
                readBtn.textContent = isThisSpeaking ? "⏹ Stop" : "🔊 Read";
                readBtn.title = "Read this text aloud";
                readBtn.setAttribute("aria-pressed", isThisSpeaking ? "true" : "false");
                readBtn.addEventListener("click", function () {
                    speakMessage(msg, msgKey);
                });
                header.appendChild(readBtn);
            }

            contentContainer.appendChild(header);

            if (!isPlayerMsg && msg.sceneImage && msg.sceneImage.url) {
                const sceneFig = document.createElement("figure");
                sceneFig.className = "turn-scene-figure";

                const sceneBtn = document.createElement("button");
                sceneBtn.type = "button";
                sceneBtn.className = "turn-scene-btn";
                sceneBtn.title = "Click to enlarge scene illustration";
                sceneBtn.addEventListener("click", function () {
                    openSceneLightbox(msg.sceneImage);
                });

                const sceneImg = document.createElement("img");
                sceneImg.className = "turn-scene-image";
                sceneImg.src = msg.sceneImage.url;
                sceneImg.alt = msg.sceneImage.caption || msg.sceneImage.prompt || "Scene illustration";
                sceneImg.loading = "lazy";
                sceneImg.addEventListener("error", function () {
                    sceneFig.style.display = "none";
                });
                if (msgIdx === messages.length - 1) {
                    sceneImg.addEventListener("load", function () {
                        chronicleFeed.scrollTop = chronicleFeed.scrollHeight;
                    });
                }

                const expandBadge = document.createElement("span");
                expandBadge.className = "turn-scene-expand-badge";
                expandBadge.textContent = "Enlarge";

                sceneBtn.appendChild(sceneImg);
                sceneBtn.appendChild(expandBadge);
                sceneFig.appendChild(sceneBtn);

                if (msg.sceneImage.caption) {
                    const captionEl = document.createElement("figcaption");
                    captionEl.className = "turn-scene-caption";
                    captionEl.textContent = msg.sceneImage.caption;
                    sceneFig.appendChild(captionEl);
                }

                contentContainer.appendChild(sceneFig);
            }

            const body = document.createElement("div");
            body.className = "msg-body";
            String(msg.content || "")
                .split(/\n+/)
                .filter(Boolean)
                .forEach(function (para) {
                    const p = document.createElement("p");
                    p.textContent = para;
                    body.appendChild(p);
                });
            contentContainer.appendChild(body);

            if (msg.rollSummary) {
                const badge = document.createElement("div");
                badge.className = "msg-roll-badge";
                badge.textContent = `🎲 ${msg.rollSummary}`;
                contentContainer.appendChild(badge);
            }

            if (Array.isArray(msg.ruleEvents) && msg.ruleEvents.length) {
                const rulesBox = document.createElement("div");
                rulesBox.className = "rule-engine-box";
                const rulesHead = document.createElement("div");
                rulesHead.className = "rule-engine-header";
                rulesHead.textContent = "⚖ Open5e 5e Rule Engine";
                rulesBox.appendChild(rulesHead);

                msg.ruleEvents.forEach(function (ev) {
                    const row = document.createElement("div");
                    row.className = "rule-event-row";
                    const outcome = String(ev.outcome || "RULE").toUpperCase();
                    const pill = document.createElement("span");
                    const isPositive = ["HIT", "CRITICAL HIT", "SUCCESS", "CAST", "CONSCIOUS", "REGAINED_1_HP", "STABILIZED", "SHORT_REST", "LONG_REST"].indexOf(outcome) !== -1;
                    const isNegative = ["MISS", "CRITICAL MISS", "FAILURE", "AUTO-FAIL", "BLOCKED", "BROKEN", "UNCONSCIOUS", "DEAD", "TWO_FAILURES", "RESTRICTED"].indexOf(outcome) !== -1;
                    pill.className =
                        "rule-event-pill" +
                        (isPositive ? " is-ok" : isNegative ? " is-warn" : " is-info");
                    pill.textContent = outcome;
                    const txt = document.createElement("span");
                    txt.className = "rule-event-text";
                    txt.textContent = ev.summary || "";
                    row.appendChild(pill);
                    row.appendChild(txt);
                    rulesBox.appendChild(row);
                });
                contentContainer.appendChild(rulesBox);
            }

            if (Array.isArray(msg.hpChanges) && msg.hpChanges.length) {
                const hpRow = document.createElement("div");
                hpRow.className = "hp-change-notes";
                msg.hpChanges.forEach(function (chg) {
                    const pill = document.createElement("span");
                    const isHeal = chg.delta > 0;
                    pill.className = "hp-change-pill " + (isHeal ? "hp-change-heal" : "hp-change-dmg");
                    pill.textContent = `${chg.targetName} ${formatSigned(chg.delta)} HP` + (chg.reason ? ` (${chg.reason})` : "");
                    hpRow.appendChild(pill);
                });
                contentContainer.appendChild(hpRow);
            }

            if (Array.isArray(msg.companionLines) && msg.companionLines.length) {
                const compBox = document.createElement("div");
                compBox.className = "companion-reactions";
                msg.companionLines.forEach(function (cl) {
                    const item = document.createElement("div");
                    item.className = "companion-reaction-item";
                    item.appendChild(createCharacterAvatarElement(cl.name, "companion", "companion-avatar"));
                    const copyWrap = document.createElement("div");
                    copyWrap.className = "companion-reaction-body";
                    const nameSpan = document.createElement("span");
                    nameSpan.className = "companion-reaction-name";
                    nameSpan.textContent = `${cl.name}:`;
                    const textSpan = document.createElement("span");
                    textSpan.textContent = cl.text;
                    copyWrap.appendChild(nameSpan);
                    copyWrap.appendChild(textSpan);
                    item.appendChild(copyWrap);
                    compBox.appendChild(item);
                });
                contentContainer.appendChild(compBox);
            }

            chronicleFeed.appendChild(card);
        });
        chronicleFeed.scrollTop = chronicleFeed.scrollHeight;

        // Pending check banner
        const pending = playState && playState.pendingCheck;
        if (pending && pending.label) {
            const dcText = pending.dc && pending.dc > 0 ? ` (DC ${pending.dc})` : "";
            pendingCheckLabel.textContent = `${pending.label}${dcText}`;
            pendingCheckReason.textContent = pending.reason || "";
            const mod = getPendingCheckModifier(pending);
            rollPendingCheckBtn.textContent = `Roll ${pending.dice || "1d20"}${mod !== 0 ? formatSigned(mod) : ""} & Submit`;
            pendingCheckBanner.style.display = "flex";
        } else {
            pendingCheckBanner.style.display = "none";
        }

        // Suggested action chips from the latest DM message
        suggestedActionsBar.textContent = "";
        const lastDm = [...messages].reverse().find(function (m) {
            return m.role === "dm";
        });
        const suggestions = (lastDm && lastDm.suggestedActions) || [];
        if (suggestions.length) {
            suggestions.forEach(function (sug) {
                const chip = document.createElement("button");
                chip.type = "button";
                chip.className = "suggestion-chip";
                chip.textContent = sug;
                chip.addEventListener("click", function () {
                    if (isBusy) {
                        return;
                    }
                    playerActionInput.value = sug;
                    submitPlayerAction();
                });
                suggestedActionsBar.appendChild(chip);
            });
            suggestedActionsBar.style.display = "flex";
        } else {
            suggestedActionsBar.style.display = "none";
        }
    }

    function getPendingCheckModifier(pending) {
        if (!pending || !pending.ability || pending.ability === "None") {
            return 0;
        }
        const heroIdx = playState ? playState.playerCharacterIndex : 0;
        const pcs = (campaignData && campaignData.playerCharacters) || [];
        const stats = (pcs[heroIdx] && pcs[heroIdx].stats) || {};
        const keyMap = {
            str: "Str",
            dex: "Dex",
            con: "Con",
            int: "Int",
            wis: "Wis",
            cha: "Cha"
        };
        const statKey = keyMap[String(pending.ability).toLowerCase().slice(0, 3)];
        if (!statKey) {
            return 0;
        }
        return abilityMod(stats[statKey]);
    }

    function renderCombatTracker() {
        const combat = (playState && playState.combat) || { active: false, round: 1, turnIndex: 0, combatants: [] };
        const combatants = combat.combatants || [];

        if (combat.active) {
            combatRoundLabel.textContent = `Active Combat — Round ${combat.round || 1}`;
            startCombatBtn.textContent = "Reroll Init";
            nextTurnBtn.style.display = "inline-block";
            endCombatBtn.style.display = "inline-block";
        } else {
            combatRoundLabel.textContent = combatants.length ? `Staged (${combatants.length})` : "Out of Combat";
            startCombatBtn.textContent = "Roll Initiative";
            nextTurnBtn.style.display = "none";
            endCombatBtn.style.display = combatants.length ? "inline-block" : "none";
        }

        // Populate campaign monsters dropdown once
        const monsters = (campaignData && campaignData.monsters) || [];
        if (campaignMonsterSelect.options.length <= 1 && monsters.length) {
            monsters.forEach(function (m, idx) {
                const opt = document.createElement("option");
                opt.value = String(idx);
                const st = m.stats || {};
                opt.textContent = `${m.name} (AC ${st.AC || "?"}, HP ${st.HP || "?"})`;
                campaignMonsterSelect.appendChild(opt);
            });
        }

        combatantsList.textContent = "";
        if (!combatants.length) {
            const p = document.createElement("p");
            p.className = "empty-hint";
            p.textContent = "Add a monster from the campaign above and click Roll Initiative to begin combat.";
            combatantsList.appendChild(p);
            return;
        }

        combatants.forEach(function (comb, idx) {
            const row = document.createElement("div");
            const isActive = combat.active && idx === (combat.turnIndex || 0);
            row.className =
                "combatant-row" +
                (isActive ? " active-turn" : "") +
                (comb.hp <= 0 ? " defeated" : "");

            const top = document.createElement("div");
            top.className = "combatant-top";
            const left = document.createElement("div");
            const initBadge = document.createElement("span");
            initBadge.className = "combatant-init-badge";
            initBadge.textContent = String(comb.initiative || 0);
            const nameEl = document.createElement("span");
            nameEl.className = "combatant-name";
            nameEl.textContent = comb.name;
            left.appendChild(initBadge);
            left.appendChild(nameEl);

            const typeEl = document.createElement("span");
            typeEl.className = "combatant-type";
            typeEl.textContent = `${comb.type} • AC ${comb.ac}`;
            top.appendChild(left);
            top.appendChild(typeEl);
            row.appendChild(top);

            const ctrl = document.createElement("div");
            ctrl.className = "combatant-controls";
            const hpTxt = document.createElement("strong");
            hpTxt.textContent = `HP ${comb.hp}/${comb.maxHp}`;
            const btns = document.createElement("div");
            btns.className = "hp-adjust-row";
            [[-5, "-5"], [-1, "-1"], [1, "+1"], [5, "+5"]].forEach(function (pair) {
                const b = document.createElement("button");
                b.type = "button";
                b.className = "mini-btn";
                b.textContent = pair[1];
                b.addEventListener("click", function () {
                    sendTabletop("combatUpdateHp", { combatantId: comb.id, delta: pair[0] });
                });
                btns.appendChild(b);
            });
            const remBtn = document.createElement("button");
            remBtn.type = "button";
            remBtn.className = "mini-btn mini-btn-danger";
            remBtn.textContent = "×";
            remBtn.title = "Remove from tracker";
            remBtn.addEventListener("click", function () {
                sendTabletop("combatRemoveCombatant", { combatantId: comb.id });
            });
            btns.appendChild(remBtn);
            ctrl.appendChild(hpTxt);
            ctrl.appendChild(btns);
            row.appendChild(ctrl);

            combatantsList.appendChild(row);
        });
    }

    function renderPlotProgress() {
        const steps = (campaignData && campaignData.mainPlotSteps) || [];
        const activeIdx = playState ? playState.currentStepIndex || 0 : 0;
        const completedSteps = new Set((playState && playState.completedSteps) || []);
        const completedSubs = (playState && playState.completedSubsections) || {};

        plotProgressList.textContent = "";
        steps.forEach(function (step, idx) {
            const card = document.createElement("div");
            card.className =
                "plot-step-item" +
                (idx === activeIdx ? " is-active" : "") +
                (completedSteps.has(idx) ? " is-done" : "");

            const top = document.createElement("div");
            top.className = "plot-step-top";

            const checkLbl = document.createElement("label");
            checkLbl.className = "plot-step-check-label";
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.checked = completedSteps.has(idx);
            cb.addEventListener("change", function () {
                sendTabletop("toggleStepComplete", { stepIndex: idx });
            });
            const span = document.createElement("span");
            span.textContent = `${idx + 1}. ${step.title}`;
            checkLbl.appendChild(cb);
            checkLbl.appendChild(span);
            top.appendChild(checkLbl);

            const focusBtn = document.createElement("button");
            focusBtn.type = "button";
            focusBtn.className = idx === activeIdx ? "mini-btn mini-btn-primary" : "mini-btn";
            focusBtn.textContent = idx === activeIdx ? "Active" : "Set Active";
            focusBtn.disabled = idx === activeIdx;
            focusBtn.addEventListener("click", function () {
                sendTabletop("setCurrentStep", { stepIndex: idx });
            });
            top.appendChild(focusBtn);
            card.appendChild(top);

            const desc = document.createElement("p");
            desc.className = "plot-step-desc";
            desc.textContent = stripHtml(step.description);
            card.appendChild(desc);

            const subs = step.subsections || [];
            if (subs.length) {
                const subDoneSet = new Set(completedSubs[String(idx)] || []);
                const subList = document.createElement("div");
                subList.className = "plot-sub-list";
                subs.forEach(function (sub, sIdx) {
                    const item = document.createElement("div");
                    item.className = "plot-sub-item";
                    const lbl = document.createElement("label");
                    const subCb = document.createElement("input");
                    subCb.type = "checkbox";
                    subCb.checked = subDoneSet.has(sIdx);
                    subCb.addEventListener("change", function () {
                        sendTabletop("toggleSubsectionComplete", {
                            stepIndex: idx,
                            subsectionIndex: sIdx
                        });
                    });
                    const subTxt = document.createElement("span");
                    subTxt.textContent = sub.title;
                    lbl.appendChild(subCb);
                    lbl.appendChild(subTxt);
                    item.appendChild(lbl);
                    subList.appendChild(item);
                });
                card.appendChild(subList);
            }

            plotProgressList.appendChild(card);
        });
    }

    function renderDiceHistory() {
        const history = (playState && playState.diceHistory) || [];
        diceHistoryList.textContent = "";
        if (!history.length) {
            const p = document.createElement("p");
            p.className = "empty-hint";
            p.textContent = "No dice rolled yet.";
            diceHistoryList.appendChild(p);
            return;
        }
        history.forEach(function (entry) {
            const row = document.createElement("div");
            row.className = "dice-history-item";
            const left = document.createElement("span");
            const nat = entry.isNat20 ? " ★NAT20" : entry.isNat1 ? " ✕NAT1" : "";
            left.textContent = `${entry.label}: ${entry.expression} [${(entry.rolls || []).join(",")}]${nat}`;
            const right = document.createElement("strong");
            right.textContent = `= ${entry.total}`;
            row.appendChild(left);
            row.appendChild(right);
            diceHistoryList.appendChild(row);
        });
    }

    function showLatestRoll(rollObj) {
        latestRollDisplay.textContent = "";
        const total = document.createElement("div");
        total.className = "latest-roll-total";
        total.textContent = String(rollObj.total);
        const meta = document.createElement("div");
        meta.className = "latest-roll-meta";
        const droppedNote =
            rollObj.dropped && rollObj.dropped.length ? ` (dropped ${rollObj.dropped.join(",")})` : "";
        const natNote = rollObj.isNat20 ? " — CRITICAL 20!" : rollObj.isNat1 ? " — CRITICAL 1!" : "";
        meta.textContent = `${rollObj.label} • ${rollObj.expression} → [${rollObj.rolls.join(",")}]${droppedNote}${natNote}`;
        const attachBtn = document.createElement("button");
        attachBtn.type = "button";
        attachBtn.className = "mini-btn mini-btn-gold";
        attachBtn.textContent = "Attach Roll to Next DM Action";
        attachBtn.addEventListener("click", function () {
            setAttachedRoll(rollObj);
            playerActionInput.focus();
        });
        latestRollDisplay.appendChild(total);
        latestRollDisplay.appendChild(meta);
        latestRollDisplay.appendChild(attachBtn);
        latestRollDisplay.style.display = "block";
    }

    function renderReference() {
        if (!campaignData) {
            return;
        }
        if (playState && document.activeElement !== sessionNotesInput) {
            sessionNotesInput.value = playState.sessionNotes || "";
        }
        if (campaignReferenceContent.childElementCount > 0) {
            return;
        }

        function addRefGroup(title, items, renderer) {
            if (!items || !items.length) {
                return;
            }
            const details = document.createElement("details");
            details.className = "ref-group";
            const summary = document.createElement("summary");
            summary.textContent = `${title} (${items.length})`;
            details.appendChild(summary);
            const list = document.createElement("div");
            list.className = "ref-list";
            items.forEach(function (item) {
                list.appendChild(renderer(item));
            });
            details.appendChild(list);
            campaignReferenceContent.appendChild(details);
        }

        // Visuals (Regional Map & Starting Point)
        const visuals = [];
        if (campaignData.startingPointImage && campaignData.startingPointImage.url) {
            visuals.push({
                title: "Starting Point",
                url: campaignData.startingPointImage.url,
                desc: campaignData.startingPointImage.description
            });
        }
        if (campaignData.mapImagePrompt && campaignData.mapImagePrompt.url) {
            visuals.push({
                title: "Regional Map",
                url: campaignData.mapImagePrompt.url,
                desc: campaignData.mapImagePrompt.description
            });
        }
        addRefGroup("Maps & Scenes", visuals, function (v) {
            const div = document.createElement("div");
            div.className = "ref-item";
            const strong = document.createElement("strong");
            strong.textContent = v.title;
            div.appendChild(strong);
            const img = document.createElement("img");
            img.className = "ref-img";
            img.src = v.url;
            img.alt = v.title;
            div.appendChild(img);
            if (v.desc) {
                const p = document.createElement("div");
                p.textContent = stripHtml(v.desc);
                div.appendChild(p);
            }
            return div;
        });

        addRefGroup("Key NPCs", campaignData.mainCharacters || [], function (npc) {
            const div = document.createElement("div");
            div.className = "ref-item";
            const st = npc.stats || {};
            const head = document.createElement("strong");
            head.textContent = `${npc.name} (${npc.role || "NPC"})`;
            div.appendChild(head);
            const meta = document.createElement("div");
            meta.textContent = `AC ${st.AC || 10} • HP ${st.HP || 10} — ${stripHtml(npc.description)}`;
            div.appendChild(meta);
            if (npc.goal) {
                const goal = document.createElement("div");
                goal.textContent = `Goal: ${npc.goal}`;
                div.appendChild(goal);
            }
            return div;
        });

        addRefGroup("Monsters", campaignData.monsters || [], function (m) {
            const div = document.createElement("div");
            div.className = "ref-item";
            const st = m.stats || {};
            const head = document.createElement("strong");
            head.textContent = `${m.name} (CR ${st.CR || "?"})`;
            div.appendChild(head);
            const meta = document.createElement("div");
            meta.textContent = `AC ${st.AC || 12} • HP ${st.HP || 15} • Speed ${st.Speed || 30} ft`;
            div.appendChild(meta);
            const desc = document.createElement("div");
            desc.textContent = stripHtml(m.description);
            div.appendChild(desc);
            return div;
        });

        addRefGroup("Magic Items & Rewards", campaignData.generatedMagicItems || [], function (it) {
            const div = document.createElement("div");
            div.className = "ref-item";
            const head = document.createElement("strong");
            head.textContent = it.title || "Magic Item";
            div.appendChild(head);
            const desc = document.createElement("div");
            desc.textContent = stripHtml(it.description);
            div.appendChild(desc);
            return div;
        });
    }

    function renderAll() {
        renderActiveHero();
        renderCompanions();
        renderChronicle();
        renderCombatTracker();
        renderPlotProgress();
        renderDiceHistory();
        renderReference();
    }

    function setTurnBusy(busy) {
        isBusy = busy;
        sendActionBtn.disabled = busy;
        rollPendingCheckBtn.disabled = busy;
        dmThinkingStatus.style.display = busy ? "inline" : "none";
    }

    async function performRoll(expression, advantage, label) {
        clearError();
        try {
            const data = await apiJson(`/api/campaigns/${encodeURIComponent(campaignId)}/play/roll`, {
                method: "POST",
                body: JSON.stringify({
                    expression: expression,
                    advantage: advantage || "normal",
                    label: label || expression
                })
            });
            if (data.playState) {
                playState = data.playState;
                renderDiceHistory();
            }
            if (data.roll) {
                await animateDiceRoll(data.roll);
                showLatestRoll(data.roll);
                return data.roll;
            }
        } catch (err) {
            showError(err.message);
        }
        return null;
    }

    function buildPlayerInitiativeRoll(stateObj) {
        const combat = stateObj && stateObj.combat;
        const combatants = (combat && combat.combatants) || [];
        const heroComb =
            combatants.find(function (c) { return c.type === "player"; }) ||
            combatants[0];
        if (!heroComb) {
            return null;
        }
        const mod = Number.parseInt(heroComb.initiativeMod, 10) || 0;
        const total = Number.parseInt(heroComb.initiative, 10) || (10 + mod);
        const rawDie = Math.max(1, Math.min(20, total - mod));
        const expr = mod !== 0 ? `1d20${formatSigned(mod)}` : "1d20";
        return {
            expression: expr,
            label: `${heroComb.name || "Hero"} Initiative`,
            advantage: "normal",
            rolls: [rawDie],
            dropped: [],
            modifier: mod,
            total: total,
            isNat20: rawDie === 20,
            isNat1: rawDie === 1
        };
    }

    async function sendTabletop(action, payload) {
        clearError();
        try {
            const data = await apiJson(`/api/campaigns/${encodeURIComponent(campaignId)}/play/tabletop`, {
                method: "POST",
                body: JSON.stringify({ action: action, payload: payload || {} })
            });
            playState = data.playState;
            renderAll();
            if (action === "combatStart") {
                const initRoll = buildPlayerInitiativeRoll(playState);
                if (initRoll) {
                    await animateDiceRoll(initRoll);
                }
            }
        } catch (err) {
            showError(err.message);
        }
    }

    async function submitPlayerAction(explicitAction, explicitRoll) {
        if (isBusy) {
            return;
        }
        const actionText = explicitAction !== undefined ? explicitAction : playerActionInput.value.trim();
        const rollToSend = explicitRoll !== undefined ? explicitRoll : attachedRoll;
        if (!actionText && !rollToSend) {
            return;
        }

        const wasCombatActive = Boolean(playState && playState.combat && playState.combat.active);
        clearError();
        setTurnBusy(true);
        try {
            const data = await apiJson(`/api/campaigns/${encodeURIComponent(campaignId)}/play/action`, {
                method: "POST",
                body: JSON.stringify({
                    action: actionText,
                    rollResult: rollToSend || null
                })
            });
            playState = data.playState;
            playerActionInput.value = "";
            setAttachedRoll(null);
            renderAll();
            if (!wasCombatActive && playState && playState.combat && playState.combat.active) {
                const initRoll = buildPlayerInitiativeRoll(playState);
                if (initRoll) {
                    animateDiceRoll(initRoll);
                }
            }
            if (ttsSupported && autoReadToggle && autoReadToggle.checked) {
                const latest = getLatestDmMessage();
                if (latest) {
                    speakMessage(latest.msg, latest.key);
                }
            }
        } catch (err) {
            showError(err.message);
        } finally {
            setTurnBusy(false);
        }
    }

    // Event Wiring
    beginAdventureBtn.addEventListener("click", async function () {
        clearError();
        beginAdventureBtn.disabled = true;
        cancelSwitchBtn.disabled = true;
        startAdventureStatus.style.display = "block";
        try {
            const data = await apiJson(`/api/campaigns/${encodeURIComponent(campaignId)}/play/start`, {
                method: "POST",
                body: JSON.stringify({ playerCharacterIndex: selectedCharIndex })
            });
            playState = data.playState;
            setAttachedRoll(null);
            showWorkspace();
            if (ttsSupported && autoReadToggle && autoReadToggle.checked) {
                const latest = getLatestDmMessage();
                if (latest) {
                    speakMessage(latest.msg, latest.key);
                }
            }
        } catch (err) {
            showError(err.message);
        } finally {
            beginAdventureBtn.disabled = false;
            cancelSwitchBtn.disabled = false;
            startAdventureStatus.style.display = "none";
        }
    });

    cancelSwitchBtn.addEventListener("click", function () {
        if (playState) {
            showWorkspace();
        }
    });

    switchCharacterBtn.addEventListener("click", function () {
        stopReading();
        showCharacterPicker();
    });

    playerActionForm.addEventListener("submit", function (event) {
        event.preventDefault();
        submitPlayerAction();
    });

    playerActionInput.addEventListener("keydown", function (event) {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            submitPlayerAction();
        }
    });

    clearAttachedRollBtn.addEventListener("click", function () {
        setAttachedRoll(null);
    });

    rollPendingCheckBtn.addEventListener("click", async function () {
        const pending = playState && playState.pendingCheck;
        if (!pending || isBusy) {
            return;
        }
        const mod = getPendingCheckModifier(pending);
        const baseDice = pending.dice || "1d20";
        const expr = mod !== 0 && !/[+-]/.test(baseDice) ? `${baseDice}${formatSigned(mod)}` : baseDice;
        const roll = await performRoll(expr, quickRollAdvantage.value, pending.label);
        if (roll) {
            await submitPlayerAction(`I attempt the ${pending.label}.`, roll);
        }
    });

    // Tool Tabs
    document.querySelectorAll(".tool-tab").forEach(function (tab) {
        tab.addEventListener("click", function () {
            const target = tab.getAttribute("data-tool-tab");
            document.querySelectorAll(".tool-tab").forEach(function (t) {
                const active = t === tab;
                t.classList.toggle("active", active);
                t.setAttribute("aria-selected", active ? "true" : "false");
            });
            document.querySelectorAll(".tool-tab-panel").forEach(function (panel) {
                panel.classList.toggle("active", panel.id === `toolTab-${target}`);
            });
        });
    });

    // Combat controls
    startCombatBtn.addEventListener("click", function () {
        sendTabletop("combatStart", {});
    });
    nextTurnBtn.addEventListener("click", function () {
        sendTabletop("combatNextTurn", {});
    });
    endCombatBtn.addEventListener("click", function () {
        sendTabletop("combatEnd", {});
    });
    addCampaignMonsterBtn.addEventListener("click", function () {
        if (campaignMonsterSelect.value === "") {
            return;
        }
        sendTabletop("combatAddMonster", {
            monsterIndex: Number.parseInt(campaignMonsterSelect.value, 10)
        });
    });
    addCustomCombBtn.addEventListener("click", function () {
        const name = customCombName.value.trim();
        if (!name) {
            showError("Enter a name for the custom combatant.");
            return;
        }
        sendTabletop("combatAddCustom", {
            name: name,
            hp: Number.parseInt(customCombHp.value, 10) || 15,
            ac: Number.parseInt(customCombAc.value, 10) || 12,
            initiativeMod: Number.parseInt(customCombInit.value, 10) || 0
        });
        customCombName.value = "";
    });

    // Dice pad
    document.querySelectorAll(".die-btn").forEach(function (btn) {
        btn.addEventListener("click", function () {
            const expr = btn.getAttribute("data-die");
            performRoll(expr, customDiceAdv.value, expr.toUpperCase());
        });
    });

    customDiceForm.addEventListener("submit", function (event) {
        event.preventDefault();
        const expr = customDiceExpr.value.trim() || "1d20";
        performRoll(expr, customDiceAdv.value, expr);
    });

    // Session notes
    saveNotesBtn.addEventListener("click", async function () {
        await sendTabletop("updateNotes", { notes: sessionNotesInput.value });
        notesSavedIndicator.textContent = "Saved";
        setTimeout(function () {
            notesSavedIndicator.textContent = "";
        }, 2000);
    });

    // Open5e D&D 5e Rules & Reference Lookup
    function renderOpen5eResults(data) {
        if (!open5eResults || !open5eStatus) {
            return;
        }
        open5eResults.textContent = "";
        const items = (data && data.results) || [];
        if (!items.length) {
            open5eStatus.textContent = "No matching 5e rules found on Open5e.";
            open5eStatus.style.display = "block";
            return;
        }
        const sourceNote =
            data.source === "open5e"
                ? `Showing ${items.length} result(s) from Open5e`
                : `Showing ${items.length} result(s) (Offline 5e SRD fallback)`;
        open5eStatus.textContent = sourceNote;
        open5eStatus.style.display = "block";

        items.forEach(function (item, idx) {
            const card = document.createElement("details");
            card.className = "open5e-card";
            if (idx === 0) {
                card.open = true;
            }

            const summary = document.createElement("summary");
            summary.className = "open5e-card-summary";

            const titleWrap = document.createElement("span");
            titleWrap.className = "open5e-card-title";
            titleWrap.textContent = item.name || "Untitled";

            const badge = document.createElement("span");
            badge.className = "open5e-cat-badge";
            badge.textContent = item.categoryLabel || item.category || "5e";

            summary.appendChild(badge);
            summary.appendChild(titleWrap);
            card.appendChild(summary);

            const body = document.createElement("div");
            body.className = "open5e-card-body";

            if (item.summary) {
                const meta = document.createElement("div");
                meta.className = "open5e-card-meta";
                meta.textContent = item.summary;
                body.appendChild(meta);
            }

            const details = item.details || {};
            if (item.category === "spells") {
                const spellBits = [];
                if (details.components) {
                    spellBits.push(`Components: ${details.components}`);
                }
                if (details.duration) {
                    spellBits.push(`Duration: ${details.duration}`);
                }
                if (details.concentration) {
                    spellBits.push("Concentration");
                }
                if (details.ritual) {
                    spellBits.push("Ritual");
                }
                if (details.classes) {
                    spellBits.push(`Classes: ${details.classes}`);
                }
                if (spellBits.length) {
                    const subMeta = document.createElement("div");
                    subMeta.className = "open5e-card-submeta";
                    subMeta.textContent = spellBits.join(" • ");
                    body.appendChild(subMeta);
                }
            }

            if (item.description) {
                const desc = document.createElement("div");
                desc.className = "open5e-card-desc";
                desc.textContent = item.description;
                body.appendChild(desc);
            }

            if (details.higherLevel) {
                const higher = document.createElement("div");
                higher.className = "open5e-card-higher";
                higher.textContent = `At Higher Levels: ${details.higherLevel}`;
                body.appendChild(higher);
            }

            const footer = document.createElement("div");
            footer.className = "open5e-card-footer";

            const link = document.createElement("a");
            link.className = "open5e-external-link";
            link.href = item.url || "https://open5e.com/";
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = "View on Open5e ↗";
            footer.appendChild(link);

            if (item.category === "monsters" && playState) {
                const addBtn = document.createElement("button");
                addBtn.type = "button";
                addBtn.className = "mini-btn mini-btn-gold";
                addBtn.textContent = "+ Add to Combat";
                addBtn.addEventListener("click", async function () {
                    await sendTabletop("combatAddCustom", {
                        name: item.name || "Monster",
                        hp: Number.parseInt(details.hp, 10) || 15,
                        ac: Number.parseInt(details.ac, 10) || 12,
                        initiativeMod: Number.parseInt(details.initiativeMod, 10) || 0,
                        type: "monster"
                    });
                    addBtn.textContent = "Added!";
                    setTimeout(function () {
                        addBtn.textContent = "+ Add to Combat";
                    }, 1500);
                });
                footer.appendChild(addBtn);
            }

            body.appendChild(footer);
            card.appendChild(body);
            open5eResults.appendChild(card);
        });
    }

    async function runOpen5eSearch(queryText, categoryValue) {
        if (!open5eStatus || !open5eResults) {
            return;
        }
        const q = (queryText || "").trim();
        const cat = (categoryValue || "all").trim();
        open5eStatus.textContent = "Searching Open5e...";
        open5eStatus.style.display = "block";
        if (open5eSearchBtn) {
            open5eSearchBtn.disabled = true;
        }
        try {
            const params = new URLSearchParams();
            if (q) {
                params.set("q", q);
            }
            params.set("category", cat);
            params.set("limit", "8");
            const data = await apiJson(`/api/rules/open5e/search?${params.toString()}`, {
                method: "GET"
            });
            renderOpen5eResults(data);
        } catch (err) {
            open5eStatus.textContent = `Open5e lookup failed: ${err.message}`;
            open5eStatus.style.display = "block";
        } finally {
            if (open5eSearchBtn) {
                open5eSearchBtn.disabled = false;
            }
        }
    }

    if (open5eSearchForm) {
        open5eSearchForm.addEventListener("submit", function (event) {
            event.preventDefault();
            runOpen5eSearch(open5eSearchInput.value, open5eCategorySelect.value);
        });
    }

    document.querySelectorAll(".open5e-chip").forEach(function (chip) {
        chip.addEventListener("click", function () {
            const cat = chip.getAttribute("data-open5e-cat") || "all";
            const q = chip.getAttribute("data-open5e-q") || "";
            if (open5eCategorySelect) {
                open5eCategorySelect.value = cat;
            }
            if (open5eSearchInput) {
                open5eSearchInput.value = q;
            }
            runOpen5eSearch(q, cat);
        });
    });

    // Boot
    async function init() {
        clearError();
        try {
            const data = await apiJson(`/api/campaigns/${encodeURIComponent(campaignId)}/play/state`, {
                method: "GET"
            });
            campaignData = data.campaign;
            playState = data.playState;
            if (playState) {
                showWorkspace();
            } else {
                showCharacterPicker();
            }
        } catch (err) {
            showError(`Unable to load campaign play view: ${err.message}`);
        }
    }

    initReadAloudControls();
    init();
})();
