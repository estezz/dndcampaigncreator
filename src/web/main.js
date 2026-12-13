const form = document.getElementById('adventure-form');
const output = document.querySelector('.output');
const spinner = document.getElementById('spinner');
const savedCampaignsList = document.getElementById('saved-campaigns-list');
const refreshCampaignsBtn = document.getElementById('refresh-campaigns-btn');

function formatUpdatedAt(isoString) {
    if (!isoString) {
        return '';
    }
    const parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) {
        return '';
    }
    return parsed.toLocaleString(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short'
    });
}

function renderSavedCampaigns(campaigns) {
    if (!savedCampaignsList) {
        return;
    }
    savedCampaignsList.textContent = '';

    if (!Array.isArray(campaigns) || campaigns.length === 0) {
        const empty = document.createElement('p');
        empty.className = 'saved-campaigns-empty';
        empty.textContent = 'No saved campaigns yet. Generate one below to get started.';
        savedCampaignsList.appendChild(empty);
        return;
    }

    campaigns.forEach((campaign) => {
        const card = document.createElement('div');
        card.className = 'saved-campaign-card';

        const info = document.createElement('div');
        info.className = 'saved-campaign-info';

        const title = document.createElement('div');
        title.className = 'saved-campaign-title';
        title.textContent = campaign.title || 'Untitled Campaign';
        info.appendChild(title);

        const metaParts = [];
        if (campaign.setting) {
            metaParts.push(campaign.setting);
        }
        if (campaign.partySize) {
            metaParts.push(`${campaign.partySize} Players`);
        }
        if (campaign.characterLevel) {
            metaParts.push(`Lvl ${campaign.characterLevel}`);
        }
        if (typeof campaign.stepCount === 'number' && campaign.stepCount > 0) {
            metaParts.push(`${campaign.stepCount} Plot Steps`);
        }
        const updatedLabel = formatUpdatedAt(campaign.updatedAt);
        if (updatedLabel) {
            metaParts.push(`Updated ${updatedLabel}`);
        }

        const meta = document.createElement('div');
        meta.className = 'saved-campaign-meta';
        meta.textContent = metaParts.join(' • ');
        info.appendChild(meta);

        const actions = document.createElement('div');
        actions.className = 'saved-campaign-actions';

        const openLink = document.createElement('a');
        openLink.className = 'campaign-open-btn';
        openLink.href = `/campaigns/${encodeURIComponent(campaign.id)}`;
        openLink.textContent = 'Open';
        actions.appendChild(openLink);

        const playLink = document.createElement('a');
        playLink.className = 'campaign-play-btn';
        playLink.href = `/campaigns/${encodeURIComponent(campaign.id)}/play`;
        playLink.textContent = 'Play';
        actions.appendChild(playLink);

        const pdfLink = document.createElement('a');
        pdfLink.className = 'campaign-pdf-btn';
        pdfLink.href = `/campaigns/${encodeURIComponent(campaign.id)}/pdf`;
        pdfLink.textContent = 'PDF';
        actions.appendChild(pdfLink);

        const deleteBtn = document.createElement('button');
        deleteBtn.type = 'button';
        deleteBtn.className = 'campaign-delete-btn';
        deleteBtn.textContent = 'Delete';
        deleteBtn.addEventListener('click', async () => {
            const confirmed = window.confirm(
                `Delete saved campaign "${campaign.title || campaign.id}"?`
            );
            if (!confirmed) {
                return;
            }
            try {
                const delResponse = await fetch(
                    `/api/campaigns/${encodeURIComponent(campaign.id)}`,
                    { method: 'DELETE' }
                );
                if (!delResponse.ok) {
                    throw new Error(`Delete failed (${delResponse.status})`);
                }
                await loadSavedCampaigns();
            } catch (err) {
                console.error('Error deleting campaign:', err);
                output.textContent = `Unable to delete campaign: ${err.message}`;
            }
        });
        actions.appendChild(deleteBtn);

        card.appendChild(info);
        card.appendChild(actions);
        savedCampaignsList.appendChild(card);
    });
}

async function loadSavedCampaigns() {
    if (!savedCampaignsList) {
        return;
    }
    try {
        const response = await fetch('/api/campaigns', {
            headers: { Accept: 'application/json' }
        });
        if (!response.ok) {
            throw new Error(`Failed to load saved campaigns (${response.status})`);
        }
        const data = await response.json();
        renderSavedCampaigns(data.campaigns || []);
    } catch (error) {
        console.error('Error loading saved campaigns:', error);
        savedCampaignsList.textContent = '';
        const errMsg = document.createElement('p');
        errMsg.className = 'saved-campaigns-empty';
        errMsg.textContent = 'Could not load previously worked on campaigns.';
        savedCampaignsList.appendChild(errMsg);
    }
}

if (refreshCampaignsBtn) {
    refreshCampaignsBtn.addEventListener('click', loadSavedCampaigns);
}

loadSavedCampaigns();

form.addEventListener('submit', async function (event) {
    event.preventDefault();

    spinner.style.display = 'block';
    output.textContent = '';

    const formData = new FormData(form);
    const jsonData = Object.fromEntries(formData);
    const jsonString = JSON.stringify(jsonData);

    try {
        const response = await fetch('/api/generate/campaign', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Accept': 'text/html'
            },
            body: jsonString
        });

        if (!response.ok) {
            let errorMessage = `Request failed (${response.status})`;
            const contentType = response.headers.get('content-type') || '';
            if (contentType.includes('application/json')) {
                const errorJson = await response.json();
                errorMessage = errorJson.error || errorMessage;
            } else {
                const errorText = (await response.text()).trim();
                if (errorText && !contentType.includes('text/html') && !errorText.startsWith('<')) {
                    errorMessage = errorText;
                }
            }
            throw new Error(errorMessage);
        }

        const campaignId = response.headers.get('X-Campaign-Id');
        if (campaignId) {
            window.location.href = `/campaigns/${encodeURIComponent(campaignId)}`;
            return;
        }

        const responseData = await response.text();
        document.write(responseData);
    } catch (error) {
        console.error('Error submitting form:', error);
        output.textContent = `An error occurred: ${error.message}`;
    } finally {
        spinner.style.display = 'none';
    }
});

// Interactive AI Story Line Workshop
const openStorylineAiBtn = document.getElementById('open-storyline-ai-btn');
const storylineModal = document.getElementById('storylineModal');
const closeStorylineModalBtn = document.getElementById('closeStorylineModal');
const cancelStorylineModalBtn = document.getElementById('cancelStorylineModalBtn');
const storylineChatFeed = document.getElementById('storylineChatFeed');
const storylineQuickChips = document.getElementById('storylineQuickChips');
const storylineChatForm = document.getElementById('storylineChatForm');
const storylineChatInput = document.getElementById('storylineChatInput');
const sendStorylineChatBtn = document.getElementById('sendStorylineChatBtn');
const resetStorylineChatBtn = document.getElementById('resetStorylineChatBtn');
const storylineChatStatus = document.getElementById('storylineChatStatus');
const storylineChatError = document.getElementById('storylineChatError');
const storylineDraftPreview = document.getElementById('storylineDraftPreview');
const storylineSuggestedSettingRow = document.getElementById('storylineSuggestedSettingRow');
const applySuggestedSettingCheckbox = document.getElementById('applySuggestedSettingCheckbox');
const suggestedSettingText = document.getElementById('suggestedSettingText');
const useStorylineDraftBtn = document.getElementById('useStorylineDraftBtn');

const campaignSettingInput = document.getElementById('campaignSetting');
const partySizeInput = document.getElementById('partySize');
const characterLevelInput = document.getElementById('characterLevel');
const numberOfSessionsInput = document.getElementById('numberOfSessions');
const hoursPerSessionInput = document.getElementById('numberOfHoursPerSession');
const storyLineInput = document.getElementById('storyLine');

const STARTER_STORYLINE_CHIPS = [
    'Pitch 3 fresh campaign hooks for this party',
    'Dark gothic mystery in a cursed frontier town',
    'High-stakes heist in a floating arcane city',
    'Political intrigue, rival guilds, and betrayal',
    'Refine and elevate my current story line'
];

let storylineHistory = [];
let storylineSuggestedSetting = null;
let storylineBusy = false;

function showStorylineError(msg) {
    if (!storylineChatError) {
        return;
    }
    storylineChatError.textContent = msg;
    storylineChatError.style.display = 'block';
}

function clearStorylineError() {
    if (!storylineChatError) {
        return;
    }
    storylineChatError.textContent = '';
    storylineChatError.style.display = 'none';
}

function setStorylineBusy(busy) {
    storylineBusy = busy;
    if (sendStorylineChatBtn) {
        sendStorylineChatBtn.disabled = busy;
    }
    if (resetStorylineChatBtn) {
        resetStorylineChatBtn.disabled = busy;
    }
    if (storylineChatStatus) {
        storylineChatStatus.style.display = busy ? 'inline' : 'none';
    }
    if (storylineQuickChips) {
        storylineQuickChips.querySelectorAll('button').forEach((btn) => {
            btn.disabled = busy;
        });
    }
}

function updateUseDraftButtonState() {
    if (!useStorylineDraftBtn || !storylineDraftPreview) {
        return;
    }
    useStorylineDraftBtn.disabled = !storylineDraftPreview.value.trim();
}

function renderStorylineChips(chips) {
    if (!storylineQuickChips) {
        return;
    }
    storylineQuickChips.textContent = '';
    (chips || []).forEach((label) => {
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'storyline-chip';
        chip.textContent = label;
        chip.disabled = storylineBusy;
        chip.addEventListener('click', () => {
            if (storylineBusy) {
                return;
            }
            sendStorylineBrainstormMessage(label);
        });
        storylineQuickChips.appendChild(chip);
    });
}

function renderStorylineFeed() {
    if (!storylineChatFeed) {
        return;
    }
    storylineChatFeed.textContent = '';

    if (storylineHistory.length === 0) {
        const welcome = document.createElement('div');
        welcome.className = 'storyline-msg storyline-msg-assistant';
        const speaker = document.createElement('span');
        speaker.className = 'storyline-msg-speaker';
        speaker.textContent = 'AI Story Architect';
        welcome.appendChild(speaker);
        const body = document.createTextNode(
            "Tell me what kind of adventure you're picturing — a genre, villain, setting twist, or mood — or pick a starter prompt below. We'll shape your initial Story Line together before generating the full campaign!"
        );
        welcome.appendChild(body);
        storylineChatFeed.appendChild(welcome);
        return;
    }

    storylineHistory.forEach((entry) => {
        const bubble = document.createElement('div');
        bubble.className =
            'storyline-msg ' +
            (entry.role === 'user' ? 'storyline-msg-user' : 'storyline-msg-assistant');
        const speaker = document.createElement('span');
        speaker.className = 'storyline-msg-speaker';
        speaker.textContent = entry.role === 'user' ? 'You' : 'AI Story Architect';
        bubble.appendChild(speaker);
        bubble.appendChild(document.createTextNode(entry.content));
        storylineChatFeed.appendChild(bubble);
    });

    storylineChatFeed.scrollTop = storylineChatFeed.scrollHeight;
}

function updateSuggestedSettingUI(setting) {
    storylineSuggestedSetting = setting || null;
    if (!storylineSuggestedSettingRow || !suggestedSettingText) {
        return;
    }
    if (storylineSuggestedSetting) {
        suggestedSettingText.textContent = storylineSuggestedSetting;
        if (applySuggestedSettingCheckbox) {
            applySuggestedSettingCheckbox.checked = true;
        }
        storylineSuggestedSettingRow.style.display = 'block';
    } else {
        suggestedSettingText.textContent = '';
        storylineSuggestedSettingRow.style.display = 'none';
    }
}

function resetStorylineWorkshop() {
    storylineHistory = [];
    clearStorylineError();
    if (storylineChatInput) {
        storylineChatInput.value = '';
    }
    if (storylineDraftPreview) {
        storylineDraftPreview.value = '';
    }
    updateSuggestedSettingUI(null);
    updateUseDraftButtonState();
    renderStorylineFeed();
    renderStorylineChips(STARTER_STORYLINE_CHIPS);
}

function openStorylineModal() {
    if (!storylineModal) {
        return;
    }
    clearStorylineError();
    if (storylineHistory.length === 0) {
        renderStorylineFeed();
        renderStorylineChips(STARTER_STORYLINE_CHIPS);
        updateUseDraftButtonState();
    }
    storylineModal.style.display = 'flex';
    storylineModal.setAttribute('aria-hidden', 'false');
    if (storylineChatInput) {
        storylineChatInput.focus();
    }
}

function closeStorylineModal() {
    if (!storylineModal || storylineBusy) {
        return;
    }
    storylineModal.style.display = 'none';
    storylineModal.setAttribute('aria-hidden', 'true');
    clearStorylineError();
}

async function sendStorylineBrainstormMessage(explicitText) {
    if (storylineBusy) {
        return;
    }
    const rawText =
        explicitText !== undefined
            ? String(explicitText).trim()
            : storylineChatInput
              ? storylineChatInput.value.trim()
              : '';
    if (!rawText) {
        showStorylineError('Enter an idea or click one of the prompts above.');
        return;
    }

    clearStorylineError();
    const priorHistory = storylineHistory.slice();
    storylineHistory.push({ role: 'user', content: rawText });
    renderStorylineFeed();
    if (storylineChatInput && explicitText === undefined) {
        storylineChatInput.value = '';
    }

    setStorylineBusy(true);
    try {
        const payload = {
            message: rawText,
            history: priorHistory,
            context: {
                campaignSetting: campaignSettingInput ? campaignSettingInput.value : '',
                partySize: partySizeInput ? partySizeInput.value : '4',
                characterLevel: characterLevelInput ? characterLevelInput.value : '2',
                numberOfSessions: numberOfSessionsInput ? numberOfSessionsInput.value : '4',
                numberOfHoursPerSession: hoursPerSessionInput ? hoursPerSessionInput.value : '3',
                currentStoryLine: storyLineInput ? storyLineInput.value : '',
                currentDraft: storylineDraftPreview ? storylineDraftPreview.value : ''
            }
        };

        const response = await fetch('/api/storyline/brainstorm', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                Accept: 'application/json'
            },
            body: JSON.stringify(payload)
        });

        const text = await response.text();
        let data = {};
        try {
            data = text ? JSON.parse(text) : {};
        } catch (_err) {
            data = { error: text || `Request failed (${response.status})` };
        }
        if (!response.ok) {
            throw new Error(data.error || `Request failed (${response.status})`);
        }

        storylineHistory.push({ role: 'assistant', content: data.reply || '' });
        renderStorylineFeed();

        if (storylineDraftPreview && data.draftStoryLine) {
            storylineDraftPreview.value = data.draftStoryLine;
            updateUseDraftButtonState();
        }
        if (Array.isArray(data.suggestedFollowUps) && data.suggestedFollowUps.length > 0) {
            renderStorylineChips(data.suggestedFollowUps);
        }
        if (data.suggestedSetting) {
            updateSuggestedSettingUI(data.suggestedSetting);
        }
    } catch (err) {
        // Roll back the unsent user bubble so the user can retry cleanly
        storylineHistory.pop();
        renderStorylineFeed();
        if (storylineChatInput && !storylineChatInput.value.trim()) {
            storylineChatInput.value = rawText;
        }
        showStorylineError(`Unable to brainstorm right now: ${err.message}`);
    } finally {
        setStorylineBusy(false);
    }
}

if (openStorylineAiBtn) {
    openStorylineAiBtn.addEventListener('click', openStorylineModal);
}
if (closeStorylineModalBtn) {
    closeStorylineModalBtn.addEventListener('click', closeStorylineModal);
}
if (cancelStorylineModalBtn) {
    cancelStorylineModalBtn.addEventListener('click', closeStorylineModal);
}
if (resetStorylineChatBtn) {
    resetStorylineChatBtn.addEventListener('click', resetStorylineWorkshop);
}
if (storylineDraftPreview) {
    storylineDraftPreview.addEventListener('input', updateUseDraftButtonState);
}
if (storylineChatForm) {
    storylineChatForm.addEventListener('submit', (event) => {
        event.preventDefault();
        sendStorylineBrainstormMessage();
    });
}
if (storylineChatInput) {
    storylineChatInput.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault();
            sendStorylineBrainstormMessage();
        }
    });
}
if (useStorylineDraftBtn) {
    useStorylineDraftBtn.addEventListener('click', () => {
        const draft = storylineDraftPreview ? storylineDraftPreview.value.trim() : '';
        if (!draft || !storyLineInput) {
            return;
        }
        storyLineInput.value = draft;
        if (
            storylineSuggestedSetting &&
            applySuggestedSettingCheckbox &&
            applySuggestedSettingCheckbox.checked &&
            campaignSettingInput
        ) {
            campaignSettingInput.value = storylineSuggestedSetting;
        }
        closeStorylineModal();
        storyLineInput.focus();
    });
}
if (storylineModal) {
    storylineModal.addEventListener('click', (event) => {
        if (event.target === storylineModal) {
            closeStorylineModal();
        }
    });
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && storylineModal.style.display === 'flex') {
            closeStorylineModal();
        }
    });
}
