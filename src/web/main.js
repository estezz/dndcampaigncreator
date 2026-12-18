import { RealisticD20Roller } from './d20_roller.js';
import { CampaignProgressShowcase } from './campaign_progress_animations.js';

const form = document.getElementById('adventure-form');
const output = document.querySelector('.output');
const spinner = document.getElementById('spinner');
const spinnerCaption = document.getElementById('spinner-caption');
const spinnerSubcaption = document.getElementById('spinner-subcaption');
const genStageBadge = document.getElementById('gen-stage-badge');
const d20Canvas = document.getElementById('d20-canvas');
const realmMapCanvas = document.getElementById('realm-map-canvas');
const dragonForgeCanvas = document.getElementById('dragon-forge-canvas');
const d20RollReadout = document.getElementById('d20-roll-readout');
const savedCampaignsList = document.getElementById('saved-campaigns-list');
const savedCampaignsSearch = document.getElementById('saved-campaigns-search');
const savedCampaignsCount = document.getElementById('saved-campaigns-count');
const refreshCampaignsBtn = document.getElementById('refresh-campaigns-btn');
const publishedCampaignsList = document.getElementById('published-campaigns-list');
const publishedCampaignsSearch = document.getElementById('published-campaigns-search');
const publishedCampaignsCount = document.getElementById('published-campaigns-count');
const refreshPublishedBtn = document.getElementById('refresh-published-btn');
const sidebarTabs = Array.from(document.querySelectorAll('[data-sidebar-tab]'));
const sidebarPanels = Array.from(document.querySelectorAll('[data-sidebar-panel]'));
const emptyOpenAiBtn = document.getElementById('empty-open-ai-btn');
const emptyOpenCampaignsBtn = document.getElementById('empty-open-campaigns-btn');
const workspaceLayout = document.getElementById('workspace-layout');
const toggleInputsPaneBtn = document.getElementById('toggle-inputs-pane-btn');
const storyPaneTitle = document.getElementById('story-pane-title');
const storyPaneActions = document.getElementById('story-pane-actions');
const storyPanePlayLink = document.getElementById('story-pane-play-link');
const storyPaneAutoplayLink = document.getElementById('story-pane-autoplay-link');
const storyPanePublishBtn = document.getElementById('story-pane-publish-btn');
const storyPanePdfLink = document.getElementById('story-pane-pdf-link');
const storyPaneFullLink = document.getElementById('story-pane-full-link');
const storyPaneEmpty = document.getElementById('story-pane-empty');
const storyPaneFrame = document.getElementById('story-pane-frame');
const editingModeBanner = document.getElementById('editing-mode-banner');
const editingModeTitle = document.getElementById('editing-mode-title');
const newCampaignBtn = document.getElementById('new-campaign-btn');
const generateBtn = document.getElementById('generate-button');
const generateBtnText = generateBtn ? generateBtn.querySelector('.btn-text') : null;
const userAccountBar = document.getElementById('user-account-bar');
const userAccountName = document.getElementById('user-account-name');
const logoutBtn = document.getElementById('logout-btn');

const pdfProgressOverlay = document.getElementById('pdf-progress-overlay');
const pdfProgressCard = pdfProgressOverlay
    ? pdfProgressOverlay.querySelector('.pdf-progress-card')
    : null;
const pdfProgressCampaignName = document.getElementById('pdf-progress-campaign-name');
const pdfProgressBarWrap = document.getElementById('pdf-progress-bar-wrap');
const pdfProgressBarFill = document.getElementById('pdf-progress-bar-fill');
const pdfProgressStageLabel = document.getElementById('pdf-progress-stage-label');
const pdfProgressPercent = document.getElementById('pdf-progress-percent');
const pdfProgressSteps = document.getElementById('pdf-progress-steps');
const pdfProgressTip = document.getElementById('pdf-progress-tip');
const pdfProgressErrorBox = document.getElementById('pdf-progress-error-box');
const pdfProgressErrorText = document.getElementById('pdf-progress-error-text');
const pdfProgressCloseBtn = document.getElementById('pdf-progress-close-btn');

const campaignSettingInput = document.getElementById('campaignSetting');
const partySizeInput = document.getElementById('partySize');
const characterLevelInput = document.getElementById('characterLevel');
const numberOfSessionsInput = document.getElementById('numberOfSessions');
const hoursPerSessionInput = document.getElementById('numberOfHoursPerSession');
const campaignDifficultyInput = document.getElementById('campaignDifficulty');
const campaignPaceInput = document.getElementById('campaignPace');
const storyLineInput = document.getElementById('storyLine');

const DEFAULT_FORM_INPUTS = {
    campaignSetting: campaignSettingInput ? campaignSettingInput.value : 'Forgotten Realms',
    partySize: partySizeInput ? partySizeInput.value : '4',
    characterLevel: characterLevelInput ? characterLevelInput.value : '2',
    numberOfSessions: numberOfSessionsInput ? numberOfSessionsInput.value : '4',
    numberOfHoursPerSession: hoursPerSessionInput ? hoursPerSessionInput.value : '3',
    campaignDifficulty: campaignDifficultyInput ? campaignDifficultyInput.value : 'Medium',
    campaignPace: campaignPaceInput ? campaignPaceInput.value : '3',
    storyLine: storyLineInput ? storyLineInput.value : ''
};

let activeCampaignId = null;
let cachedCampaigns = [];
let cachedPublishedCampaigns = [];

function switchSidebarTab(tabName) {
    if (!tabName) {
        return;
    }
    sidebarTabs.forEach((btn) => {
        const isTarget = btn.getAttribute('data-sidebar-tab') === tabName;
        btn.classList.toggle('is-active', isTarget);
        btn.setAttribute('aria-selected', isTarget ? 'true' : 'false');
    });
    sidebarPanels.forEach((panel) => {
        const isTarget = panel.getAttribute('data-sidebar-panel') === tabName;
        panel.classList.toggle('is-active', isTarget);
    });
    if (workspaceLayout && workspaceLayout.classList.contains('inputs-collapsed')) {
        workspaceLayout.classList.remove('inputs-collapsed');
        if (toggleInputsPaneBtn) {
            toggleInputsPaneBtn.textContent = '← Hide Panel';
        }
    }
}

sidebarTabs.forEach((btn) => {
    btn.addEventListener('click', () => {
        switchSidebarTab(btn.getAttribute('data-sidebar-tab'));
    });
});

const d20Roller = d20Canvas
    ? new RealisticD20Roller(d20Canvas, {
          onRollStarted() {
              if (d20RollReadout) {
                  d20RollReadout.textContent = 'Rolling d20...';
                  d20RollReadout.classList.remove('is-crit');
              }
          },
          onFaceSettled(value) {
              if (!d20RollReadout) {
                  return;
              }
              if (value === 20) {
                  d20RollReadout.textContent = 'Natural 20!';
                  d20RollReadout.classList.add('is-crit');
              } else {
                  d20RollReadout.textContent = `Rolled ${value}`;
                  d20RollReadout.classList.remove('is-crit');
              }
          }
      })
    : null;

const progressShowcase = new CampaignProgressShowcase({
    durationMs: 10000,
    d20Roller,
    mapCanvas: realmMapCanvas,
    forgeCanvas: dragonForgeCanvas,
    stagePanels: spinner ? Array.from(spinner.querySelectorAll('.gen-stage-panel')) : [],
    stagePills: spinner ? Array.from(spinner.querySelectorAll('.gen-stage-pill')) : [],
    stageBadgeEl: genStageBadge,
    captionEl: spinnerCaption,
    subCaptionEl: spinnerSubcaption
});

function setSpinnerVisible(visible, caption) {
    if (spinnerCaption && caption) {
        spinnerCaption.textContent = caption;
    }
    if (!spinner) {
        return;
    }
    const show = Boolean(visible);
    spinner.classList.toggle('is-visible', show);
    if (show) {
        progressShowcase.start(caption);
    } else {
        progressShowcase.stop();
    }
}

function populateFormInputs(inputs) {
    if (!inputs || typeof inputs !== 'object') {
        return;
    }
    if (campaignSettingInput && inputs.campaignSetting !== undefined) {
        campaignSettingInput.value = String(inputs.campaignSetting);
    }
    if (partySizeInput && inputs.partySize !== undefined) {
        partySizeInput.value = String(inputs.partySize);
    }
    if (characterLevelInput && inputs.characterLevel !== undefined) {
        characterLevelInput.value = String(inputs.characterLevel);
    }
    if (numberOfSessionsInput && inputs.numberOfSessions !== undefined) {
        numberOfSessionsInput.value = String(inputs.numberOfSessions);
    }
    if (hoursPerSessionInput && inputs.numberOfHoursPerSession !== undefined) {
        hoursPerSessionInput.value = String(inputs.numberOfHoursPerSession);
    }
    if (campaignDifficultyInput && inputs.campaignDifficulty !== undefined) {
        const diffVal = String(inputs.campaignDifficulty);
        const hasOption = Array.from(campaignDifficultyInput.options).some(
            (opt) => opt.value === diffVal
        );
        campaignDifficultyInput.value = hasOption
            ? diffVal
            : DEFAULT_FORM_INPUTS.campaignDifficulty;
    }
    if (campaignPaceInput && inputs.campaignPace !== undefined) {
        const paceVal = String(inputs.campaignPace);
        const hasOption = Array.from(campaignPaceInput.options).some(
            (opt) => opt.value === paceVal
        );
        campaignPaceInput.value = hasOption ? paceVal : DEFAULT_FORM_INPUTS.campaignPace;
    }
    if (storyLineInput && inputs.storyLine !== undefined) {
        storyLineInput.value = String(inputs.storyLine);
    }
}

function syncEditingModeUI(campaignTitle) {
    const isEditing = Boolean(activeCampaignId);
    if (editingModeBanner) {
        editingModeBanner.style.display = isEditing ? 'flex' : 'none';
    }
    if (editingModeTitle) {
        editingModeTitle.textContent = isEditing ? campaignTitle || activeCampaignId : '';
    }
    if (generateBtnText) {
        generateBtnText.textContent = isEditing ? 'Update Current Campaign' : 'Awaken the Dragon';
    }
}

async function loadCampaignInputsIntoForm(campaignId) {
    try {
        const response = await fetch(`/api/campaigns/${encodeURIComponent(campaignId)}/inputs`, {
            headers: { Accept: 'application/json' }
        });
        if (!response.ok) {
            return;
        }
        const data = await response.json();
        if (activeCampaignId !== campaignId) {
            return;
        }
        if (data.inputs) {
            populateFormInputs(data.inputs);
            if (
                storylineModal &&
                storylineModal.style.display === 'flex' &&
                storylineBoundCampaignId === campaignId &&
                storylineDraftSource === 'synced' &&
                storylineDraftPreview
            ) {
                const loadedStory = String(data.inputs.storyLine || '').trim();
                storylineOriginalSnapshot = loadedStory;
                storylineDraftPreview.value = loadedStory;
                updateUseDraftButtonState();
                syncStorylineDraftMetaUI();
            }
        }
        if (data.title) {
            if (storyPaneTitle) {
                storyPaneTitle.textContent = data.title;
            }
            if (editingModeTitle) {
                editingModeTitle.textContent = data.title;
            }
        }
    } catch (err) {
        console.error('Error loading campaign inputs:', err);
    }
}

function updateActiveCardHighlight() {
    if (!savedCampaignsList) {
        return;
    }
    savedCampaignsList.querySelectorAll('.saved-campaign-card').forEach((card) => {
        const isMatch = activeCampaignId && card.getAttribute('data-campaign-id') === activeCampaignId;
        card.classList.toggle('is-active', Boolean(isMatch));
    });
}

function clearStoryPane(resetInputs) {
    activeCampaignId = null;
    if (storyPaneTitle) {
        storyPaneTitle.textContent = 'Campaign Story';
    }
    if (storyPaneActions) {
        storyPaneActions.style.display = 'none';
    }
    if (storyPaneFrame) {
        storyPaneFrame.style.display = 'none';
        storyPaneFrame.removeAttribute('src');
    }
    if (storyPaneEmpty) {
        storyPaneEmpty.style.display = 'flex';
    }
    syncEditingModeUI('');
    if (resetInputs) {
        populateFormInputs(DEFAULT_FORM_INPUTS);
    }
    updateActiveCardHighlight();
    if (window.history && typeof window.history.replaceState === 'function') {
        window.history.replaceState(null, '', '/');
    }
}

function openCampaignInStoryPane(campaignId, campaignTitle, options) {
    if (!campaignId) {
        return;
    }
    const opts = options || {};
    activeCampaignId = campaignId;
    const encodedId = encodeURIComponent(campaignId);
    const campaignUrl = `/campaigns/${encodedId}`;
    const frameUrl = opts.forceReload ? `${campaignUrl}?_t=${Date.now()}` : campaignUrl;

    if (storyPaneTitle) {
        storyPaneTitle.textContent = campaignTitle || 'Campaign Story';
    }
    if (storyPanePlayLink) {
        storyPanePlayLink.href = `${campaignUrl}/play`;
    }
    if (storyPaneAutoplayLink) {
        storyPaneAutoplayLink.href = `${campaignUrl}/autoplay`;
    }
    if (storyPanePdfLink) {
        storyPanePdfLink.href = `${campaignUrl}/pdf`;
    }
    if (storyPaneFullLink) {
        storyPaneFullLink.href = campaignUrl;
    }
    if (storyPaneActions) {
        storyPaneActions.style.display = 'flex';
    }
    if (storyPaneEmpty) {
        storyPaneEmpty.style.display = 'none';
    }
    if (storyPaneFrame) {
        storyPaneFrame.style.display = 'block';
        storyPaneFrame.src = frameUrl;
    }
    syncEditingModeUI(campaignTitle || 'Campaign Story');
    syncStoryPanePublishButton();
    updateActiveCardHighlight();

    if (!opts.skipInputsFetch) {
        loadCampaignInputsIntoForm(campaignId);
    }

    if (window.history && typeof window.history.replaceState === 'function') {
        window.history.replaceState(null, '', `/?campaign=${encodedId}`);
    }
}

if (storyPaneFrame) {
    storyPaneFrame.addEventListener('load', () => {
        try {
            const frameTitle =
                storyPaneFrame.contentDocument &&
                storyPaneFrame.contentDocument.querySelector('.title');
            if (frameTitle && frameTitle.textContent.trim()) {
                const resolvedTitle = frameTitle.textContent.trim();
                if (storyPaneTitle) {
                    storyPaneTitle.textContent = resolvedTitle;
                }
                if (editingModeTitle && activeCampaignId) {
                    editingModeTitle.textContent = resolvedTitle;
                }
            }
        } catch (_err) {
            // Ignore cross-origin frame access errors
        }
    });
}

if (newCampaignBtn) {
    newCampaignBtn.addEventListener('click', () => {
        output.textContent = '';
        clearStoryPane(true);
        switchSidebarTab('builder');
        if (campaignSettingInput) {
            campaignSettingInput.focus();
        }
    });
}

function toggleSidebarCollapsed() {
    if (!workspaceLayout || !toggleInputsPaneBtn) {
        return;
    }
    const collapsed = workspaceLayout.classList.toggle('inputs-collapsed');
    toggleInputsPaneBtn.textContent = collapsed ? '→ Show Panel' : '← Hide Panel';
}

if (toggleInputsPaneBtn && workspaceLayout) {
    toggleInputsPaneBtn.addEventListener('click', toggleSidebarCollapsed);
}

document.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'b') {
        const tag = (event.target && event.target.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select') {
            return;
        }
        event.preventDefault();
        toggleSidebarCollapsed();
    }
});

if (emptyOpenCampaignsBtn) {
    emptyOpenCampaignsBtn.addEventListener('click', () => {
        switchSidebarTab('campaigns');
        if (savedCampaignsSearch) {
            savedCampaignsSearch.focus();
        }
    });
}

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
    if (Array.isArray(campaigns)) {
        cachedCampaigns = campaigns;
    }
    if (savedCampaignsCount) {
        savedCampaignsCount.textContent = String(cachedCampaigns.length);
    }
    savedCampaignsList.textContent = '';

    if (cachedCampaigns.length === 0) {
        const empty = document.createElement('p');
        empty.className = 'saved-campaigns-empty';
        empty.textContent = 'No saved campaigns yet. Use the Builder tab to generate one.';
        savedCampaignsList.appendChild(empty);
        return;
    }

    const filterQuery = savedCampaignsSearch
        ? savedCampaignsSearch.value.trim().toLowerCase()
        : '';
    const visibleCampaigns = filterQuery
        ? cachedCampaigns.filter((c) => {
              const hay = `${c.title || ''} ${c.setting || ''}`.toLowerCase();
              return hay.includes(filterQuery);
          })
        : cachedCampaigns;

    if (visibleCampaigns.length === 0) {
        const empty = document.createElement('p');
        empty.className = 'saved-campaigns-empty';
        empty.textContent = `No campaigns match "${savedCampaignsSearch.value.trim()}".`;
        savedCampaignsList.appendChild(empty);
        return;
    }

    visibleCampaigns.forEach((campaign) => {
        const card = document.createElement('div');
        card.className = 'saved-campaign-card';
        card.setAttribute('data-campaign-id', campaign.id);
        if (activeCampaignId && campaign.id === activeCampaignId) {
            card.classList.add('is-active');
        }

        const info = document.createElement('div');
        info.className = 'saved-campaign-info';

        const title = document.createElement('div');
        title.className = 'saved-campaign-title is-clickable';
        title.title = 'Click to open campaign';
        title.textContent = campaign.title || 'Untitled Campaign';
        title.addEventListener('click', () => {
            openCampaignInStoryPane(campaign.id, campaign.title);
        });
        if (campaign.published) {
            const pubBadge = document.createElement('span');
            pubBadge.className = 'campaign-published-badge';
            pubBadge.textContent = 'Published';
            title.appendChild(pubBadge);
        }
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
        openLink.addEventListener('click', (event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) {
                return;
            }
            event.preventDefault();
            openCampaignInStoryPane(campaign.id, campaign.title);
        });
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
        pdfLink.addEventListener('click', (event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) {
                return;
            }
            event.preventDefault();
            downloadCampaignPdfWithProgress(
                pdfLink.href,
                campaign.title || 'Campaign Tome'
            );
        });
        actions.appendChild(pdfLink);

        const publishBtn = document.createElement('button');
        publishBtn.type = 'button';
        publishBtn.className =
            'campaign-publish-btn' + (campaign.published ? ' is-published' : '');
        publishBtn.textContent = campaign.published ? 'Unpublish' : 'Publish';
        publishBtn.title = campaign.published
            ? 'Make this campaign private again'
            : 'Publish this campaign so any user can play it';
        publishBtn.addEventListener('click', async () => {
            publishBtn.disabled = true;
            try {
                await toggleCampaignPublished(campaign.id, !campaign.published);
            } finally {
                publishBtn.disabled = false;
            }
        });
        actions.appendChild(publishBtn);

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
                if (activeCampaignId === campaign.id) {
                    clearStoryPane(true);
                }
                await loadSavedCampaigns(false);
                await loadPublishedCampaigns();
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

async function loadCurrentUser() {
    if (!userAccountBar) {
        return;
    }
    try {
        const response = await fetch('/api/auth/me', {
            headers: { Accept: 'application/json' }
        });
        if (!response.ok) {
            return;
        }
        const data = await response.json();
        if (data.authenticated && data.user) {
            if (userAccountName) {
                userAccountName.textContent = data.user.displayName || data.user.username;
            }
            userAccountBar.style.display = 'flex';
        } else if (data.authRequired) {
            window.location.href = '/login';
        }
    } catch (err) {
        console.error('Error loading user session:', err);
    }
}

if (logoutBtn) {
    logoutBtn.addEventListener('click', async () => {
        logoutBtn.disabled = true;
        try {
            await fetch('/api/auth/logout', { method: 'POST' });
        } catch (err) {
            console.error('Error logging out:', err);
        } finally {
            window.location.href = '/login';
        }
    });
}

async function loadSavedCampaigns(autoSelectInitial) {
    if (!savedCampaignsList) {
        return;
    }
    try {
        const response = await fetch('/api/campaigns', {
            headers: { Accept: 'application/json' }
        });
        if (response.status === 401) {
            window.location.href = '/login';
            return;
        }
        if (!response.ok) {
            throw new Error(`Failed to load saved campaigns (${response.status})`);
        }
        const data = await response.json();
        const campaigns = data.campaigns || [];
        renderSavedCampaigns(campaigns);
        syncStoryPanePublishButton();

        if (autoSelectInitial && !activeCampaignId) {
            const params = new URLSearchParams(window.location.search);
            const requestedId = params.get('campaign');
            if (campaigns.length > 0) {
                const initial =
                    (requestedId && campaigns.find((c) => c.id === requestedId)) || campaigns[0];
                if (initial) {
                    openCampaignInStoryPane(initial.id, initial.title);
                }
            } else if (
                requestedId &&
                window.history &&
                typeof window.history.replaceState === 'function'
            ) {
                window.history.replaceState(null, '', '/');
            }
        }
    } catch (error) {
        console.error('Error loading saved campaigns:', error);
        savedCampaignsList.textContent = '';
        const errMsg = document.createElement('p');
        errMsg.className = 'saved-campaigns-empty';
        errMsg.textContent = 'Could not load previously worked on campaigns.';
        savedCampaignsList.appendChild(errMsg);
    }
}

function syncStoryPanePublishButton() {
    if (!storyPanePublishBtn) {
        return;
    }
    const active = activeCampaignId
        ? cachedCampaigns.find((c) => c.id === activeCampaignId)
        : null;
    const isPublished = Boolean(active && active.published);
    storyPanePublishBtn.textContent = isPublished ? '🌐 Published ✓' : '🌐 Publish';
    storyPanePublishBtn.classList.toggle('is-published', isPublished);
    storyPanePublishBtn.title = isPublished
        ? 'Published for any user to play — click to unpublish'
        : 'Publish this campaign so any user can play it';
}

async function toggleCampaignPublished(campaignId, nextPublished) {
    if (!campaignId) {
        return;
    }
    try {
        const resp = await fetch(
            `/api/campaigns/${encodeURIComponent(campaignId)}/publish`,
            {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    Accept: 'application/json'
                },
                body: JSON.stringify({ published: Boolean(nextPublished) })
            }
        );
        if (resp.status === 401) {
            window.location.href = '/login';
            return;
        }
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
            throw new Error(data.error || `Publish update failed (${resp.status})`);
        }
        output.textContent = data.published
            ? 'Campaign published! Any user can now play it from Published Campaigns.'
            : 'Campaign unpublished and returned to private.';
        await loadSavedCampaigns(false);
        await loadPublishedCampaigns();
        syncStoryPanePublishButton();
    } catch (err) {
        console.error('Error toggling publish state:', err);
        output.textContent = `Unable to update publish status: ${err.message}`;
    }
}

function renderPublishedCampaigns(campaigns) {
    if (!publishedCampaignsList) {
        return;
    }
    if (Array.isArray(campaigns)) {
        cachedPublishedCampaigns = campaigns;
    }
    if (publishedCampaignsCount) {
        publishedCampaignsCount.textContent = String(cachedPublishedCampaigns.length);
    }
    publishedCampaignsList.textContent = '';

    if (cachedPublishedCampaigns.length === 0) {
        const empty = document.createElement('p');
        empty.className = 'saved-campaigns-empty';
        empty.textContent = 'No published campaigns yet. Click Publish on any of your campaigns so other users can play it!';
        publishedCampaignsList.appendChild(empty);
        return;
    }

    const filterQuery = publishedCampaignsSearch
        ? publishedCampaignsSearch.value.trim().toLowerCase()
        : '';
    const list = filterQuery
        ? cachedPublishedCampaigns.filter((c) => {
              const hay = `${c.title || ''} ${c.setting || ''} ${c.publishedBy || ''}`.toLowerCase();
              return hay.includes(filterQuery);
          })
        : cachedPublishedCampaigns;

    if (list.length === 0) {
        const empty = document.createElement('p');
        empty.className = 'saved-campaigns-empty';
        empty.textContent = `No published campaigns match "${publishedCampaignsSearch.value.trim()}".`;
        publishedCampaignsList.appendChild(empty);
        return;
    }

    list.forEach((campaign) => {
        const card = document.createElement('div');
        card.className = 'saved-campaign-card published-campaign-card';
        card.setAttribute('data-published-campaign-id', campaign.id);

        const info = document.createElement('div');
        info.className = 'saved-campaign-info';

        const title = document.createElement('div');
        title.className = 'saved-campaign-title';
        title.textContent = campaign.title || 'Untitled Campaign';
        const authorTag = document.createElement('span');
        authorTag.className = 'published-author-tag';
        authorTag.textContent = `by ${campaign.publishedBy || 'Community DM'}`;
        title.appendChild(authorTag);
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
        const meta = document.createElement('div');
        meta.className = 'saved-campaign-meta';
        meta.textContent = metaParts.join(' • ');
        info.appendChild(meta);

        const actions = document.createElement('div');
        actions.className = 'saved-campaign-actions';

        const playLink = document.createElement('a');
        playLink.className = 'campaign-play-btn';
        playLink.href = `/campaigns/${encodeURIComponent(campaign.id)}/play`;
        playLink.textContent = '⚔ Play';
        actions.appendChild(playLink);

        const autoPlayLink = document.createElement('a');
        autoPlayLink.className = 'campaign-autoplay-btn';
        autoPlayLink.href = `/campaigns/${encodeURIComponent(campaign.id)}/autoplay`;
        autoPlayLink.textContent = 'Auto-Play PDF';
        actions.appendChild(autoPlayLink);

        card.appendChild(info);
        card.appendChild(actions);
        publishedCampaignsList.appendChild(card);
    });
}

async function loadPublishedCampaigns() {
    if (!publishedCampaignsList) {
        return;
    }
    try {
        const response = await fetch('/api/campaigns/published', {
            headers: { Accept: 'application/json' }
        });
        if (response.status === 401) {
            return;
        }
        if (!response.ok) {
            throw new Error(`Failed to load published campaigns (${response.status})`);
        }
        const data = await response.json();
        renderPublishedCampaigns(data.campaigns || []);
    } catch (err) {
        console.error('Error loading published campaigns:', err);
        publishedCampaignsList.textContent = '';
        const errMsg = document.createElement('p');
        errMsg.className = 'saved-campaigns-empty';
        errMsg.textContent = 'Could not load published campaigns.';
        publishedCampaignsList.appendChild(errMsg);
    }
}

if (storyPanePublishBtn) {
    storyPanePublishBtn.addEventListener('click', async () => {
        if (!activeCampaignId) {
            return;
        }
        const active = cachedCampaigns.find((c) => c.id === activeCampaignId);
        const nextPublished = !(active && active.published);
        storyPanePublishBtn.disabled = true;
        try {
            await toggleCampaignPublished(activeCampaignId, nextPublished);
        } finally {
            storyPanePublishBtn.disabled = false;
        }
    });
}

if (refreshCampaignsBtn) {
    refreshCampaignsBtn.addEventListener('click', () => loadSavedCampaigns(false));
}
if (refreshPublishedBtn) {
    refreshPublishedBtn.addEventListener('click', () => loadPublishedCampaigns());
}
if (savedCampaignsSearch) {
    savedCampaignsSearch.addEventListener('input', () => renderSavedCampaigns());
}
if (publishedCampaignsSearch) {
    publishedCampaignsSearch.addEventListener('input', () => renderPublishedCampaigns());
}

loadCurrentUser();
loadSavedCampaigns(true);
loadPublishedCampaigns();

form.addEventListener('submit', async function (event) {
    event.preventDefault();

    const isUpdatingExisting = Boolean(activeCampaignId);
    const targetUrl = isUpdatingExisting
        ? `/api/campaigns/${encodeURIComponent(activeCampaignId)}/update-inputs`
        : '/api/generate/campaign';

    setSpinnerVisible(
        true,
        isUpdatingExisting
            ? 'Updating your current campaign with the revised inputs...'
            : 'Awakening the dragon and forging your campaign...'
    );
    output.textContent = '';

    const formData = new FormData(form);
    const jsonData = Object.fromEntries(formData);
    const jsonString = JSON.stringify(jsonData);

    try {
        const response = await fetch(targetUrl, {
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

        const campaignId = response.headers.get('X-Campaign-Id') || activeCampaignId;
        if (campaignId) {
            openCampaignInStoryPane(
                campaignId,
                isUpdatingExisting && storyPaneTitle ? storyPaneTitle.textContent : 'New Campaign',
                { forceReload: true, skipInputsFetch: true }
            );
            await loadSavedCampaigns(false);
            const matched = cachedCampaigns.find((c) => c.id === campaignId);
            if (matched && matched.title) {
                if (storyPaneTitle) {
                    storyPaneTitle.textContent = matched.title;
                }
                if (editingModeTitle) {
                    editingModeTitle.textContent = matched.title;
                }
            }
            return;
        }

        const responseData = await response.text();
        if (storyPaneFrame) {
            if (storyPaneEmpty) {
                storyPaneEmpty.style.display = 'none';
            }
            storyPaneFrame.style.display = 'block';
            storyPaneFrame.srcdoc = responseData;
            return;
        }
        document.write(responseData);
    } catch (error) {
        console.error('Error submitting form:', error);
        output.textContent = `An error occurred: ${error.message}`;
    } finally {
        setSpinnerVisible(false);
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
const storylineModalSubtitle = document.getElementById('storylineModalSubtitle');
const storylineDraftLabel = document.getElementById('storylineDraftLabel');
const storylineDraftStatusBadge = document.getElementById('storylineDraftStatusBadge');
const revertStorylineDraftBtn = document.getElementById('revertStorylineDraftBtn');
const storylineSuggestedSettingRow = document.getElementById('storylineSuggestedSettingRow');
const applySuggestedSettingCheckbox = document.getElementById('applySuggestedSettingCheckbox');
const suggestedSettingText = document.getElementById('suggestedSettingText');
const useStorylineDraftBtn = document.getElementById('useStorylineDraftBtn');

const STARTER_STORYLINE_CHIPS = [
    'Pitch 3 fresh campaign hooks for this party',
    'Dark gothic mystery in a cursed frontier town',
    'High-stakes heist in a floating arcane city',
    'Political intrigue, rival guilds, and betrayal',
    'Refine and elevate my current story line'
];

const CAMPAIGN_REFINE_STORYLINE_CHIPS = [
    'Refine and elevate this current story line',
    'Add a darker plot twist to this story line',
    'Deepen the villain and raise the stakes',
    'Tie the story line more closely to the party',
    'Tighten and polish my manual edits'
];

let storylineHistory = [];
let storylineSuggestedSetting = null;
let storylineBusy = false;
let storylineBoundCampaignId = undefined;
let storylineOriginalSnapshot = '';
let storylineDraftSource = 'synced'; // 'synced' | 'manual' | 'ai'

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

function getActiveCampaignTitleForWorkshop() {
    if (!activeCampaignId) {
        return '';
    }
    const fromBanner = editingModeTitle && editingModeTitle.textContent.trim();
    if (fromBanner) {
        return fromBanner;
    }
    const matched = cachedCampaigns.find((c) => c.id === activeCampaignId);
    return (matched && matched.title) || activeCampaignId;
}

function syncStorylineDraftMetaUI() {
    const isViewingCampaign = Boolean(activeCampaignId);
    const campaignTitle = getActiveCampaignTitleForWorkshop();
    const currentDraftText = storylineDraftPreview ? storylineDraftPreview.value.trim() : '';
    const hasOriginal = Boolean(storylineOriginalSnapshot);
    const differsFromOriginal = hasOriginal && currentDraftText !== storylineOriginalSnapshot;

    if (storylineModalSubtitle) {
        storylineModalSubtitle.textContent = isViewingCampaign
            ? `Refining the story line for "${campaignTitle}" — edit the current story line directly on the right or brainstorm updates with the AI on the left.`
            : 'Chat back and forth with the AI Story Architect or edit your story line draft directly.';
    }
    if (storylineDraftLabel) {
        storylineDraftLabel.textContent = isViewingCampaign
            ? 'Current Campaign Story Line'
            : 'Current Story Line Draft';
    }
    if (storylineDraftStatusBadge) {
        if (!currentDraftText) {
            storylineDraftStatusBadge.style.display = 'none';
        } else if (storylineDraftSource === 'ai') {
            storylineDraftStatusBadge.textContent = 'Updated by AI (still editable)';
            storylineDraftStatusBadge.className = 'storyline-draft-badge is-ai';
            storylineDraftStatusBadge.style.display = 'inline-block';
        } else if (storylineDraftSource === 'manual' && differsFromOriginal) {
            storylineDraftStatusBadge.textContent = 'Edited Manually';
            storylineDraftStatusBadge.className = 'storyline-draft-badge is-manual';
            storylineDraftStatusBadge.style.display = 'inline-block';
        } else {
            storylineDraftStatusBadge.textContent = isViewingCampaign
                ? 'Loaded from Current Campaign'
                : 'Loaded from Form';
            storylineDraftStatusBadge.className = 'storyline-draft-badge is-synced';
            storylineDraftStatusBadge.style.display = 'inline-block';
        }
    }
    if (revertStorylineDraftBtn) {
        revertStorylineDraftBtn.style.display = differsFromOriginal ? 'inline-block' : 'none';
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
        const campaignTitle = getActiveCampaignTitleForWorkshop();
        const hasLoadedStory = Boolean(storylineDraftPreview && storylineDraftPreview.value.trim());
        const welcomeText = activeCampaignId && hasLoadedStory
            ? `I've loaded the current story line for "${campaignTitle}" on the right. You can edit it manually right there, or tell me how you'd like to expand, twist, or reshape it — any manual edits you make are automatically shared with me!`
            : hasLoadedStory
            ? "I've loaded your current Story Line on the right. Edit it directly or chat with me here to brainstorm twists, villains, and hooks together!"
            : "Tell me what kind of adventure you're picturing — a genre, villain, setting twist, or mood — or pick a starter prompt below. We'll shape your initial Story Line together before generating the full campaign!";
        const body = document.createTextNode(welcomeText);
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
    const currentFormStory = storyLineInput ? storyLineInput.value.trim() : '';
    storylineOriginalSnapshot = currentFormStory;
    storylineDraftSource = 'synced';
    if (storylineChatInput) {
        storylineChatInput.value = '';
    }
    if (storylineDraftPreview) {
        storylineDraftPreview.value = currentFormStory;
    }
    updateSuggestedSettingUI(null);
    updateUseDraftButtonState();
    syncStorylineDraftMetaUI();
    renderStorylineFeed();
    renderStorylineChips(
        activeCampaignId && currentFormStory
            ? CAMPAIGN_REFINE_STORYLINE_CHIPS
            : STARTER_STORYLINE_CHIPS
    );
}

function openStorylineModal() {
    if (!storylineModal) {
        return;
    }
    clearStorylineError();
    const targetCampaignKey = activeCampaignId || null;
    const currentFormStory = storyLineInput ? storyLineInput.value.trim() : '';
    const switchedCampaign = storylineBoundCampaignId !== targetCampaignKey;

    if (switchedCampaign) {
        storylineBoundCampaignId = targetCampaignKey;
        storylineHistory = [];
        storylineOriginalSnapshot = currentFormStory;
        storylineDraftSource = 'synced';
        updateSuggestedSettingUI(null);
        if (storylineDraftPreview) {
            storylineDraftPreview.value = currentFormStory;
        }
        renderStorylineFeed();
        renderStorylineChips(
            activeCampaignId && currentFormStory
                ? CAMPAIGN_REFINE_STORYLINE_CHIPS
                : STARTER_STORYLINE_CHIPS
        );
    } else {
        storylineOriginalSnapshot = currentFormStory;
        if (storylineDraftPreview && !storylineDraftPreview.value.trim() && currentFormStory) {
            storylineDraftPreview.value = currentFormStory;
            storylineDraftSource = 'synced';
        }
        if (storylineHistory.length === 0) {
            renderStorylineFeed();
            renderStorylineChips(
                activeCampaignId && currentFormStory
                    ? CAMPAIGN_REFINE_STORYLINE_CHIPS
                    : STARTER_STORYLINE_CHIPS
            );
        }
    }

    updateUseDraftButtonState();
    syncStorylineDraftMetaUI();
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
                campaignDifficulty: campaignDifficultyInput ? campaignDifficultyInput.value : 'Medium',
                campaignPace: campaignPaceInput ? campaignPaceInput.value : '3',
                campaignTitle: getActiveCampaignTitleForWorkshop(),
                isExistingCampaign: Boolean(activeCampaignId),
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
            storylineDraftSource = 'ai';
            updateUseDraftButtonState();
            syncStorylineDraftMetaUI();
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
if (emptyOpenAiBtn) {
    emptyOpenAiBtn.addEventListener('click', () => {
        switchSidebarTab('builder');
        openStorylineModal();
    });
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
    storylineDraftPreview.addEventListener('input', () => {
        storylineDraftSource = 'manual';
        updateUseDraftButtonState();
        syncStorylineDraftMetaUI();
    });
}
if (revertStorylineDraftBtn) {
    revertStorylineDraftBtn.addEventListener('click', () => {
        if (!storylineDraftPreview) {
            return;
        }
        storylineDraftPreview.value = storylineOriginalSnapshot;
        storylineDraftSource = 'synced';
        updateUseDraftButtonState();
        syncStorylineDraftMetaUI();
        storylineDraftPreview.focus();
    });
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
        switchSidebarTab('builder');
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

// =========================================================================
// D&D Themed PDF Binding Progress Screen
// =========================================================================
const PDF_PROGRESS_STAGES = [
    { percent: 18, label: 'Unrolling the Ancient Parchment…' },
    { percent: 44, label: 'Illuminating Maps & Portraits…' },
    { percent: 72, label: 'Inscribing Character Grimoires…' },
    { percent: 92, label: "Sealing the Dragon's Wax…" }
];

const PDF_PROGRESS_TIPS = [
    "Scribe's Note: Each hero's character sheet is bound onto its own printable page with checkable spell slots.",
    "Scribe's Note: Regional maps and scene illustrations are embedded directly into your campaign tome.",
    "Scribe's Note: Print double-sided for a classic adventure booklet, or hand out individual hero sheets at the table.",
    "Scribe's Note: You can edit any section or image anytime and re-bind a fresh PDF."
];

let pdfProgressTimer = null;
let pdfDownloadInFlight = false;

function stopPdfProgressTimer() {
    if (pdfProgressTimer !== null) {
        window.clearInterval(pdfProgressTimer);
        pdfProgressTimer = null;
    }
}

function setPdfProgressState(percent, stageIndex, customLabel) {
    const clamped = Math.max(0, Math.min(100, Math.round(percent)));
    if (pdfProgressBarFill) {
        pdfProgressBarFill.style.width = `${clamped}%`;
    }
    if (pdfProgressBarWrap) {
        pdfProgressBarWrap.setAttribute('aria-valuenow', String(clamped));
    }
    if (pdfProgressPercent) {
        pdfProgressPercent.textContent = `${clamped}%`;
    }
    if (pdfProgressStageLabel) {
        const stage = PDF_PROGRESS_STAGES[Math.min(stageIndex, PDF_PROGRESS_STAGES.length - 1)];
        pdfProgressStageLabel.textContent = customLabel || (stage ? stage.label : 'Binding PDF…');
    }
    if (pdfProgressSteps) {
        const items = pdfProgressSteps.querySelectorAll('.pdf-step-item');
        items.forEach((item, idx) => {
            const rune = item.querySelector('.pdf-step-rune');
            if (clamped >= 100 || idx < stageIndex) {
                item.classList.remove('is-active');
                item.classList.add('is-done');
                if (rune) {
                    rune.textContent = '✓';
                }
            } else if (idx === stageIndex) {
                item.classList.add('is-active');
                item.classList.remove('is-done');
                if (rune) {
                    rune.textContent = '✦';
                }
            } else {
                item.classList.remove('is-active', 'is-done');
                if (rune) {
                    rune.textContent = '✧';
                }
            }
        });
    }
}

function hidePdfProgressOverlay() {
    stopPdfProgressTimer();
    if (pdfProgressOverlay) {
        pdfProgressOverlay.style.display = 'none';
    }
    if (pdfProgressCard) {
        pdfProgressCard.classList.remove('is-complete');
    }
}

function showPdfProgressError(message) {
    stopPdfProgressTimer();
    if (pdfProgressErrorText) {
        pdfProgressErrorText.textContent = message;
    }
    if (pdfProgressErrorBox) {
        pdfProgressErrorBox.style.display = 'block';
    }
    if (pdfProgressStageLabel) {
        pdfProgressStageLabel.textContent = 'The arcane binding failed.';
    }
}

if (pdfProgressCloseBtn) {
    pdfProgressCloseBtn.addEventListener('click', hidePdfProgressOverlay);
}

async function downloadCampaignPdfWithProgress(pdfUrl, campaignTitle) {
    if (!pdfUrl || pdfUrl === '#' || pdfDownloadInFlight) {
        return;
    }
    pdfDownloadInFlight = true;
    const cleanTitle = (campaignTitle || 'Campaign Tome').trim();

    if (pdfProgressOverlay) {
        if (pdfProgressCard) {
            pdfProgressCard.classList.remove('is-complete');
        }
        if (pdfProgressErrorBox) {
            pdfProgressErrorBox.style.display = 'none';
        }
        if (pdfProgressCampaignName) {
            pdfProgressCampaignName.textContent = `“${cleanTitle}”`;
        }
        if (pdfProgressTip) {
            pdfProgressTip.textContent = PDF_PROGRESS_TIPS[0];
        }
        setPdfProgressState(8, 0);
        pdfProgressOverlay.style.display = 'flex';
    }

    let currentPercent = 8;
    let stageIdx = 0;
    let tipIdx = 0;
    let tickCount = 0;
    stopPdfProgressTimer();
    pdfProgressTimer = window.setInterval(() => {
        tickCount += 1;
        if (currentPercent < 94) {
            const stepBoost = currentPercent < 40 ? 6 : currentPercent < 75 ? 4 : 1.5;
            currentPercent = Math.min(94, currentPercent + stepBoost);
            if (currentPercent >= 78) {
                stageIdx = 3;
            } else if (currentPercent >= 50) {
                stageIdx = 2;
            } else if (currentPercent >= 24) {
                stageIdx = 1;
            } else {
                stageIdx = 0;
            }
            setPdfProgressState(currentPercent, stageIdx);
        }
        if (tickCount % 6 === 0 && pdfProgressTip) {
            tipIdx = (tipIdx + 1) % PDF_PROGRESS_TIPS.length;
            pdfProgressTip.textContent = PDF_PROGRESS_TIPS[tipIdx];
        }
    }, 380);

    try {
        const response = await fetch(pdfUrl, {
            method: 'GET',
            headers: { Accept: 'application/pdf' }
        });
        if (response.status === 401) {
            hidePdfProgressOverlay();
            window.location.href = '/login';
            return;
        }
        if (!response.ok) {
            let errMessage = `PDF export failed (${response.status}).`;
            try {
                const errJson = await response.json();
                if (errJson && errJson.error) {
                    errMessage = errJson.error;
                }
            } catch (_ignore) {
                // Keep status-based fallback
            }
            throw new Error(errMessage);
        }

        const blob = await response.blob();
        let filename = `${cleanTitle.replace(/[^A-Za-z0-9_-]+/g, '_') || 'campaign'}.pdf`;
        const disposition = response.headers.get('content-disposition') || '';
        const match = disposition.match(/filename="([^"]+)"/i);
        if (match && match[1]) {
            filename = match[1];
        }

        stopPdfProgressTimer();
        if (pdfProgressCard) {
            pdfProgressCard.classList.add('is-complete');
        }
        setPdfProgressState(100, PDF_PROGRESS_STAGES.length, 'Tome Sealed — Starting Download!');

        const blobUrl = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = blobUrl;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);

        window.setTimeout(() => {
            hidePdfProgressOverlay();
        }, 650);
    } catch (error) {
        console.error('Error downloading campaign PDF:', error);
        if (pdfProgressOverlay) {
            showPdfProgressError(error.message || 'Unable to generate PDF right now.');
        } else if (output) {
            output.textContent = `Unable to download PDF: ${error.message}`;
        }
    } finally {
        pdfDownloadInFlight = false;
    }
}

if (storyPanePdfLink) {
    storyPanePdfLink.addEventListener('click', (event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) {
            return;
        }
        const href = storyPanePdfLink.getAttribute('href');
        if (!href || href === '#') {
            return;
        }
        event.preventDefault();
        const title = storyPaneTitle ? storyPaneTitle.textContent : 'Campaign Tome';
        downloadCampaignPdfWithProgress(href, title);
    });
}
