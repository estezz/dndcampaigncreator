document.getElementById("download-button").addEventListener('click', function () {
    // 1. Get the content of the target element
    const content = document.getElementById('content-to-download').innerHTML;

    // 2. Create a blob from the HTML content
    const blob = new Blob([content], { type: 'text/html' });

    // 3. Create a temporary anchor element
    const a = document.createElement('a');
    a.download = "{{title | escape}}.html"; // Set the filename
    a.href = URL.createObjectURL(blob);

    // 4. Trigger the download
    a.click();

    // 5. Clean up
    URL.revokeObjectURL(a.href);
});

const downloadPdfButton = document.getElementById("download-pdf-button");
if (downloadPdfButton) {
    downloadPdfButton.addEventListener("click", async function () {
        if (downloadPdfButton.disabled) {
            return;
        }
        const originalText = downloadPdfButton.textContent;
        downloadPdfButton.disabled = true;
        downloadPdfButton.textContent = "Generating PDF...";

        try {
            const response = await fetch("/api/campaign/download/pdf", {
                method: "GET",
                headers: { Accept: "application/pdf" }
            });
            if (!response.ok) {
                throw new Error(await parseApiErrorResponse(response));
            }
            const blob = await response.blob();
            let filename = "{{title | escape}}.pdf";
            const disposition = response.headers.get("content-disposition") || "";
            const match = disposition.match(/filename="([^"]+)"/i);
            if (match && match[1]) {
                filename = match[1];
            }

            const link = document.createElement("a");
            link.href = URL.createObjectURL(blob);
            link.download = filename;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(link.href);
        } catch (error) {
            console.error("Error downloading campaign PDF:", error);
            window.alert(`Unable to download PDF: ${error.message}`);
        } finally {
            downloadPdfButton.disabled = false;
            downloadPdfButton.textContent = originalText;
        }
    });
}

// Interactive Campaign Section Editor (AI + Manual for all 11 sections)
let lastModalTrigger = null;

function focusEditedTarget(targetElement, options) {
    if (!targetElement) {
        return;
    }
    const opts = options || {};
    const scrollBlock = opts.block || "start";
    const highlight = opts.highlight !== false;

    const focusAndScroll = function () {
        if (!targetElement.isConnected) {
            return;
        }
        if (!targetElement.hasAttribute("tabindex") && !targetElement.matches("a, button, input, select, textarea")) {
            targetElement.setAttribute("tabindex", "-1");
            targetElement.addEventListener(
                "blur",
                function onBlurCleanup() {
                    targetElement.removeAttribute("tabindex");
                },
                { once: true }
            );
        }
        if (typeof targetElement.scrollIntoView === "function") {
            targetElement.scrollIntoView({ behavior: "smooth", block: scrollBlock });
        }
        try {
            targetElement.focus({ preventScroll: true });
        } catch (_err) {
            targetElement.focus();
        }
        if (highlight) {
            targetElement.classList.remove("edited-target-flash");
            void targetElement.offsetWidth;
            targetElement.classList.add("edited-target-flash");
            window.setTimeout(function () {
                targetElement.classList.remove("edited-target-flash");
            }, 1600);
        }
    };

    if (typeof window.requestAnimationFrame === "function") {
        window.requestAnimationFrame(focusAndScroll);
    } else {
        focusAndScroll();
    }
}

function restoreLastModalTrigger() {
    const trigger = lastModalTrigger;
    lastModalTrigger = null;
    if (trigger && trigger.isConnected) {
        try {
            trigger.focus({ preventScroll: true });
        } catch (_err) {
            trigger.focus();
        }
    }
}

const modal = document.getElementById("myModal");
const editModalContent = document.getElementById("editModalContent");
const editForm = document.getElementById("editForm");
const elementID = document.getElementById("elementID");
const sectionEditMode = document.getElementById("sectionEditMode");
const aiSectionEditFields = document.getElementById("aiSectionEditFields");
const manualSectionEditFields = document.getElementById("manualSectionEditFields");
const manualFieldsContainer = document.getElementById("manualFieldsContainer");
const manualRegenerateImagesRow = document.getElementById("manualRegenerateImagesRow");
const manualRegenerateImages = document.getElementById("manualRegenerateImages");
const promptInput = document.getElementById("prompt");
const modalSectionTitle = document.getElementById("modalSectionTitle");
const closeModalBtn = document.getElementById("closeModal");
const cancelEditBtn = document.getElementById("cancelEdit");
const submitEditBtn = document.getElementById("submitEdit");
const editError = document.getElementById("editError");
const editStatus = document.getElementById("editStatus");
const sectionEditModeTabs = modal.querySelectorAll(".section-edit-mode-tab");

const IMAGE_SECTIONS = new Set([
    "start",
    "mainplot",
    "regional_map",
    "npcs",
    "monsters",
    "rewards",
    "magicItems",
    "player_characters"
]);
const STAT_BLOCK_KEYS = [
    "AC", "HP", "Initiative", "Speed", "Swim",
    "Str", "Dex", "Con", "Int", "Wis", "Cha",
    "CR", "XP", "PB"
];

let isSubmittingEdit = false;
let manualDraftData = null;
let manualLoadedSectionId = null;

async function parseApiErrorResponse(response) {
    let errorMessage = `Request failed (${response.status})`;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
        try {
            const errorJson = await response.json();
            if (errorJson && errorJson.error) {
                return errorJson.error;
            }
        } catch (_parseErr) {
            return errorMessage;
        }
        return errorMessage;
    }

    const errorText = (await response.text()).trim();
    if (!errorText || contentType.includes("text/html") || errorText.startsWith("<")) {
        if (response.status === 503) {
            return "The AI service is temporarily experiencing high demand. Please try again in a few seconds.";
        }
        return `Server error (${response.status}). Please try again.`;
    }
    return errorText;
}

function showEditError(message) {
    editError.textContent = message;
    editError.style.display = "block";
}

function clearEditError() {
    editError.textContent = "";
    editError.style.display = "none";
}

function setSubmittingState(submitting, statusText) {
    isSubmittingEdit = submitting;
    submitEditBtn.disabled = submitting;
    cancelEditBtn.disabled = submitting;
    closeModalBtn.disabled = submitting;
    sectionEditModeTabs.forEach(function (tab) {
        tab.disabled = submitting;
    });
    if (statusText) {
        editStatus.textContent = statusText;
    }
    editStatus.style.display = submitting ? "block" : "none";
}

function defaultStatBlock() {
    return {
        AC: 12, Initiative: 0, HP: 15, Speed: 30, Swim: 0,
        Str: 10, Dex: 10, Con: 10, Int: 10, Wis: 10, Cha: 10,
        CR: 1, XP: 200, PB: 2
    };
}

function defaultImageObject() {
    return { url: "", description: "", prompt: "" };
}

function createFieldGroup(labelText, inputType, value, onChange) {
    const group = document.createElement("div");
    group.className = "manual-field-group";
    const lbl = document.createElement("label");
    lbl.textContent = labelText;
    group.appendChild(lbl);

    let control;
    if (inputType === "textarea") {
        control = document.createElement("textarea");
        control.value = value == null ? "" : String(value);
        control.addEventListener("input", function () {
            onChange(control.value);
        });
    } else if (inputType === "number") {
        control = document.createElement("input");
        control.type = "number";
        control.value = value == null ? 0 : value;
        control.addEventListener("input", function () {
            const parsed = Number.parseInt(control.value, 10);
            onChange(Number.isNaN(parsed) ? 0 : parsed);
        });
    } else {
        control = document.createElement("input");
        control.type = "text";
        control.value = value == null ? "" : String(value);
        control.addEventListener("input", function () {
            onChange(control.value);
        });
    }
    group.appendChild(control);
    return group;
}

function createImageSubEditor(imageObj, summaryLabel) {
    const details = document.createElement("details");
    details.className = "manual-subdetails";
    const summary = document.createElement("summary");
    summary.textContent = summaryLabel || "Image Details";
    details.appendChild(summary);

    const body = document.createElement("div");
    body.className = "manual-subdetails-body";
    body.appendChild(createFieldGroup("Image Description", "textarea", imageObj.description, function (v) {
        imageObj.description = v;
    }));
    body.appendChild(createFieldGroup("Image Prompt", "textarea", imageObj.prompt, function (v) {
        imageObj.prompt = v;
    }));
    body.appendChild(createFieldGroup("Image URL", "text", imageObj.url, function (v) {
        imageObj.url = v;
    }));
    details.appendChild(body);
    return details;
}

function createStatsSubEditor(statsObj) {
    const details = document.createElement("details");
    details.className = "manual-subdetails";
    const summary = document.createElement("summary");
    summary.textContent = "Stat Block (AC, HP, Abilities, CR/XP/PB)";
    details.appendChild(summary);

    const grid = document.createElement("div");
    grid.className = "manual-stats-grid manual-subdetails-body";
    STAT_BLOCK_KEYS.forEach(function (statKey) {
        grid.appendChild(createFieldGroup(statKey, "number", statsObj[statKey], function (v) {
            statsObj[statKey] = v;
        }));
    });
    details.appendChild(grid);
    return details;
}

function createSubListEditor(summaryTitle, items, addLabel, defaultFactory, renderRowFields, onMutate) {
    const details = document.createElement("details");
    details.className = "manual-subdetails";
    const summary = document.createElement("summary");
    summary.textContent = `${summaryTitle} (${items.length})`;
    details.appendChild(summary);

    const body = document.createElement("div");
    body.className = "manual-subdetails-body";

    items.forEach(function (entry, idx) {
        const card = document.createElement("div");
        card.className = "manual-item-card";

        const header = document.createElement("div");
        header.className = "manual-item-header";
        const heading = document.createElement("span");
        heading.className = "manual-item-title";
        heading.textContent = entry.name || entry.title || `${summaryTitle} #${idx + 1}`;
        header.appendChild(heading);

        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "manual-remove-btn";
        removeBtn.textContent = "Remove";
        removeBtn.addEventListener("click", function () {
            items.splice(idx, 1);
            onMutate();
        });
        header.appendChild(removeBtn);
        card.appendChild(header);

        renderRowFields(card, entry);
        body.appendChild(card);
    });

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "manual-add-btn";
    addBtn.textContent = addLabel;
    addBtn.addEventListener("click", function () {
        items.push(defaultFactory());
        onMutate();
    });
    body.appendChild(addBtn);

    details.appendChild(body);
    return details;
}

function renderSinglePlayerCharacterFields(container, pc, rerender) {
    if (!pc.stats) { pc.stats = defaultStatBlock(); }
    if (!pc.image) { pc.image = defaultImageObject(); }
    if (!pc.money) { pc.money = { goldPieces: 0, silverPieces: 0, copperPieces: 0 }; }
    if (!Array.isArray(pc.skills)) { pc.skills = []; }
    if (!Array.isArray(pc.attacks)) { pc.attacks = []; }
    if (!Array.isArray(pc.spells)) { pc.spells = []; }
    if (!Array.isArray(pc.equipment)) { pc.equipment = []; }
    if (!Array.isArray(pc.features)) { pc.features = []; }
    ["proficienciesArmor", "proficienciesWeapons", "proficienciesTools", "proficienciesLanguages"].forEach(function (k) {
        if (!Array.isArray(pc[k])) { pc[k] = []; }
    });

    const idRow1 = document.createElement("div");
    idRow1.className = "manual-grid-2";
    idRow1.appendChild(createFieldGroup("Name", "text", pc.name, function (v) { pc.name = v; }));
    idRow1.appendChild(createFieldGroup("Class", "text", pc.characterClass, function (v) { pc.characterClass = v; }));
    container.appendChild(idRow1);

    const idRow2 = document.createElement("div");
    idRow2.className = "manual-grid-2";
    idRow2.appendChild(createFieldGroup("Level", "number", pc.level, function (v) { pc.level = v; }));
    idRow2.appendChild(createFieldGroup("Race", "text", pc.race, function (v) { pc.race = v; }));
    container.appendChild(idRow2);

    const idRow3 = document.createElement("div");
    idRow3.className = "manual-grid-2";
    idRow3.appendChild(createFieldGroup("Background", "text", pc.background, function (v) { pc.background = v; }));
    idRow3.appendChild(createFieldGroup("Alignment", "text", pc.alignment, function (v) { pc.alignment = v; }));
    container.appendChild(idRow3);

    container.appendChild(createFieldGroup("Description", "textarea", pc.description, function (v) {
        pc.description = v;
    }));
    container.appendChild(createStatsSubEditor(pc.stats));

    const moneyDetails = document.createElement("details");
    moneyDetails.className = "manual-subdetails";
    const moneySum = document.createElement("summary");
    moneySum.textContent = "Currency & Proficiencies";
    moneyDetails.appendChild(moneySum);
    const moneyBody = document.createElement("div");
    moneyBody.className = "manual-subdetails-body";
    const coinGrid = document.createElement("div");
    coinGrid.className = "manual-stats-grid";
    coinGrid.appendChild(createFieldGroup("GP", "number", pc.money.goldPieces, function (v) { pc.money.goldPieces = v; }));
    coinGrid.appendChild(createFieldGroup("SP", "number", pc.money.silverPieces, function (v) { pc.money.silverPieces = v; }));
    coinGrid.appendChild(createFieldGroup("CP", "number", pc.money.copperPieces, function (v) { pc.money.copperPieces = v; }));
    moneyBody.appendChild(coinGrid);

    const parseCsv = function (raw) {
        return raw.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    };
    moneyBody.appendChild(createFieldGroup("Armor Proficiencies (comma-separated)", "text", pc.proficienciesArmor.join(", "), function (v) { pc.proficienciesArmor = parseCsv(v); }));
    moneyBody.appendChild(createFieldGroup("Weapon Proficiencies (comma-separated)", "text", pc.proficienciesWeapons.join(", "), function (v) { pc.proficienciesWeapons = parseCsv(v); }));
    moneyBody.appendChild(createFieldGroup("Tool Proficiencies (comma-separated)", "text", pc.proficienciesTools.join(", "), function (v) { pc.proficienciesTools = parseCsv(v); }));
    moneyBody.appendChild(createFieldGroup("Languages (comma-separated)", "text", pc.proficienciesLanguages.join(", "), function (v) { pc.proficienciesLanguages = parseCsv(v); }));
    moneyDetails.appendChild(moneyBody);
    container.appendChild(moneyDetails);

    const rpDetails = document.createElement("details");
    rpDetails.className = "manual-subdetails";
    const rpSum = document.createElement("summary");
    rpSum.textContent = "Personality, Ideals, Bonds & Flaws";
    rpDetails.appendChild(rpSum);
    const rpBody = document.createElement("div");
    rpBody.className = "manual-subdetails-body";
    rpBody.appendChild(createFieldGroup("Personality Traits", "textarea", pc.personalityTraits, function (v) { pc.personalityTraits = v; }));
    rpBody.appendChild(createFieldGroup("Ideals", "textarea", pc.ideals, function (v) { pc.ideals = v; }));
    rpBody.appendChild(createFieldGroup("Bonds", "textarea", pc.bonds, function (v) { pc.bonds = v; }));
    rpBody.appendChild(createFieldGroup("Flaws", "textarea", pc.flaws, function (v) { pc.flaws = v; }));
    rpDetails.appendChild(rpBody);
    container.appendChild(rpDetails);

    container.appendChild(createSubListEditor(
        "Skills",
        pc.skills,
        "+ Add Skill",
        function () { return { name: "Perception", proficiency: true, attribute: "Wis", description: "" }; },
        function (subCard, sk) {
            const row = document.createElement("div");
            row.className = "manual-grid-2";
            row.appendChild(createFieldGroup("Name", "text", sk.name, function (v) { sk.name = v; }));
            row.appendChild(createFieldGroup("Attribute", "text", sk.attribute, function (v) { sk.attribute = v; }));
            subCard.appendChild(row);
            const profRow = document.createElement("label");
            profRow.className = "manual-checkbox-row";
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.checked = Boolean(sk.proficiency);
            cb.addEventListener("change", function () { sk.proficiency = cb.checked; });
            profRow.appendChild(cb);
            const sp = document.createElement("span");
            sp.textContent = "Proficient";
            profRow.appendChild(sp);
            subCard.appendChild(profRow);
            subCard.appendChild(createFieldGroup("Description", "textarea", sk.description, function (v) { sk.description = v; }));
        },
        rerender
    ));

    container.appendChild(createSubListEditor(
        "Attacks",
        pc.attacks,
        "+ Add Attack",
        function () { return { name: "New Attack", level: 0, bonus: 3, damage: 6, description: "" }; },
        function (subCard, atk) {
            subCard.appendChild(createFieldGroup("Name", "text", atk.name, function (v) { atk.name = v; }));
            const row = document.createElement("div");
            row.className = "manual-stats-grid";
            row.appendChild(createFieldGroup("Bonus", "number", atk.bonus, function (v) { atk.bonus = v; }));
            row.appendChild(createFieldGroup("Damage", "number", atk.damage, function (v) { atk.damage = v; }));
            row.appendChild(createFieldGroup("Level", "number", atk.level, function (v) { atk.level = v; }));
            subCard.appendChild(row);
            subCard.appendChild(createFieldGroup("Description", "textarea", atk.description, function (v) { atk.description = v; }));
        },
        rerender
    ));

    container.appendChild(createSubListEditor(
        "Spells",
        pc.spells,
        "+ Add Spell",
        function () { return { name: "New Spell", level: 1, bonus: 0, damage: 0, description: "" }; },
        function (subCard, spItem) {
            subCard.appendChild(createFieldGroup("Name", "text", spItem.name, function (v) { spItem.name = v; }));
            const row = document.createElement("div");
            row.className = "manual-stats-grid";
            row.appendChild(createFieldGroup("Level", "number", spItem.level, function (v) { spItem.level = v; }));
            row.appendChild(createFieldGroup("Bonus", "number", spItem.bonus, function (v) { spItem.bonus = v; }));
            row.appendChild(createFieldGroup("Damage", "number", spItem.damage, function (v) { spItem.damage = v; }));
            subCard.appendChild(row);
            subCard.appendChild(createFieldGroup("Description", "textarea", spItem.description, function (v) { spItem.description = v; }));
        },
        rerender
    ));

    container.appendChild(createSubListEditor(
        "Equipment",
        pc.equipment,
        "+ Add Equipment",
        function () { return { name: "New Item", bonus: 0, damage: 0 }; },
        function (subCard, eq) {
            subCard.appendChild(createFieldGroup("Name", "text", eq.name, function (v) { eq.name = v; }));
            const row = document.createElement("div");
            row.className = "manual-grid-2";
            row.appendChild(createFieldGroup("Bonus", "number", eq.bonus, function (v) { eq.bonus = v; }));
            row.appendChild(createFieldGroup("Damage", "number", eq.damage, function (v) { eq.damage = v; }));
            subCard.appendChild(row);
        },
        rerender
    ));

    container.appendChild(createSubListEditor(
        "Features & Traits",
        pc.features,
        "+ Add Feature",
        function () { return { name: "New Feature", description: "" }; },
        function (subCard, feat) {
            subCard.appendChild(createFieldGroup("Name", "text", feat.name, function (v) { feat.name = v; }));
            subCard.appendChild(createFieldGroup("Description", "textarea", feat.description, function (v) { feat.description = v; }));
        },
        rerender
    ));

    container.appendChild(createImageSubEditor(pc.image, "Portrait Details"));
}

function renderManualSectionForm(sectionId, data) {
    manualFieldsContainer.textContent = "";
    const rerender = function () {
        renderManualSectionForm(sectionId, data);
    };

    if (sectionId === "setup") {
        manualFieldsContainer.appendChild(createFieldGroup("Setting", "text", data.setting, function (v) {
            data.setting = v;
        }));
        manualFieldsContainer.appendChild(createFieldGroup("History", "textarea", data.history, function (v) {
            data.history = v;
        }));
        manualFieldsContainer.appendChild(createFieldGroup("Atmosphere", "textarea", data.atmosphere, function (v) {
            data.atmosphere = v;
        }));
        manualFieldsContainer.appendChild(createFieldGroup("Setup", "textarea", data.setup, function (v) {
            data.setup = v;
        }));
        return;
    }

    if (sectionId === "start" || sectionId === "regional_map") {
        const fieldKey = sectionId === "start" ? "startingPointImage" : "mapImagePrompt";
        if (!data[fieldKey] || typeof data[fieldKey] !== "object") {
            data[fieldKey] = defaultImageObject();
        }
        const img = data[fieldKey];
        manualFieldsContainer.appendChild(createFieldGroup("Description", "textarea", img.description, function (v) {
            img.description = v;
        }));
        manualFieldsContainer.appendChild(createFieldGroup("Image Prompt", "textarea", img.prompt, function (v) {
            img.prompt = v;
        }));
        manualFieldsContainer.appendChild(createFieldGroup("Image URL", "text", img.url, function (v) {
            img.url = v;
        }));
        return;
    }

    if (sectionId === "hooks" || sectionId === "twists") {
        const listKey = sectionId === "hooks" ? "plotHooks" : "generatedPlotTwists";
        const itemLabel = sectionId === "hooks" ? "Plot Hook" : "Plot Twist";
        if (!Array.isArray(data[listKey])) {
            data[listKey] = [];
        }
        data[listKey].forEach(function (item, idx) {
            const card = document.createElement("div");
            card.className = "manual-item-card";
            const header = document.createElement("div");
            header.className = "manual-item-header";
            const titleEl = document.createElement("span");
            titleEl.className = "manual-item-title";
            titleEl.textContent = `${itemLabel} #${idx + 1}`;
            header.appendChild(titleEl);
            const rem = document.createElement("button");
            rem.type = "button";
            rem.className = "manual-remove-btn";
            rem.textContent = "Remove";
            rem.addEventListener("click", function () {
                data[listKey].splice(idx, 1);
                rerender();
            });
            header.appendChild(rem);
            card.appendChild(header);

            card.appendChild(createFieldGroup("Title", "text", item.title, function (v) {
                item.title = v;
            }));
            card.appendChild(createFieldGroup("Description", "textarea", item.description, function (v) {
                item.description = v;
            }));
            manualFieldsContainer.appendChild(card);
        });
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "manual-add-btn";
        addBtn.textContent = `+ Add ${itemLabel}`;
        addBtn.addEventListener("click", function () {
            data[listKey].push({ title: `New ${itemLabel}`, description: "" });
            rerender();
        });
        manualFieldsContainer.appendChild(addBtn);
        return;
    }

    if (sectionId === "mainplot") {
        if (!Array.isArray(data.mainPlotSteps)) {
            data.mainPlotSteps = [];
        }
        data.mainPlotSteps.forEach(function (step, idx) {
            if (!Array.isArray(step.subsections)) {
                step.subsections = [];
            }
            if (!Array.isArray(step.media)) {
                step.media = [];
            }
            const card = document.createElement("div");
            card.className = "manual-item-card";
            const header = document.createElement("div");
            header.className = "manual-item-header";
            const titleEl = document.createElement("span");
            titleEl.className = "manual-item-title";
            titleEl.textContent = `Step #${idx + 1}`;
            header.appendChild(titleEl);
            const rem = document.createElement("button");
            rem.type = "button";
            rem.className = "manual-remove-btn";
            rem.textContent = "Remove";
            rem.addEventListener("click", function () {
                data.mainPlotSteps.splice(idx, 1);
                rerender();
            });
            header.appendChild(rem);
            card.appendChild(header);

            card.appendChild(createFieldGroup("Title", "text", step.title, function (v) {
                step.title = v;
            }));
            card.appendChild(createFieldGroup("Description", "textarea", step.description, function (v) {
                step.description = v;
            }));
            card.appendChild(createSubListEditor(
                "Maps & Images",
                step.media,
                "+ Add Map / Image",
                function () {
                    return { kind: "map", title: "New Map", url: "", description: "", prompt: "" };
                },
                function (mediaCard, item) {
                    const kindGroup = document.createElement("div");
                    kindGroup.className = "manual-field-group";
                    const kindLbl = document.createElement("label");
                    kindLbl.textContent = "Type";
                    kindGroup.appendChild(kindLbl);
                    const select = document.createElement("select");
                    select.style.padding = "7px 9px";
                    select.style.border = "1px solid var(--accent-gold)";
                    select.style.borderRadius = "4px";
                    select.style.fontFamily = "inherit";
                    [["map", "Battle / Location Map"], ["image", "Scene Image"]].forEach(function (pair) {
                        const opt = document.createElement("option");
                        opt.value = pair[0];
                        opt.textContent = pair[1];
                        if ((item.kind || "image") === pair[0]) {
                            opt.selected = true;
                        }
                        select.appendChild(opt);
                    });
                    select.addEventListener("change", function () {
                        item.kind = select.value;
                    });
                    kindGroup.appendChild(select);
                    mediaCard.appendChild(kindGroup);
                    mediaCard.appendChild(createFieldGroup("Title", "text", item.title, function (v) {
                        item.title = v;
                    }));
                    mediaCard.appendChild(createFieldGroup("Image URL", "text", item.url, function (v) {
                        item.url = v;
                    }));
                    mediaCard.appendChild(createFieldGroup("Description / Caption", "textarea", item.description, function (v) {
                        item.description = v;
                    }));
                    mediaCard.appendChild(createFieldGroup("Image Prompt", "textarea", item.prompt, function (v) {
                        item.prompt = v;
                    }));
                },
                rerender
            ));
            card.appendChild(createSubListEditor(
                "Subsections",
                step.subsections,
                "+ Add Subsection",
                function () {
                    return { title: "New Subsection", description: "" };
                },
                function (subCard, sub) {
                    subCard.appendChild(createFieldGroup("Title", "text", sub.title, function (v) {
                        sub.title = v;
                    }));
                    subCard.appendChild(createFieldGroup("Description", "textarea", sub.description, function (v) {
                        sub.description = v;
                    }));
                },
                rerender
            ));
            manualFieldsContainer.appendChild(card);
        });
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "manual-add-btn";
        addBtn.textContent = "+ Add Plot Step";
        addBtn.addEventListener("click", function () {
            data.mainPlotSteps.push({ title: "New Plot Step", description: "", subsections: [], media: [] });
            rerender();
        });
        manualFieldsContainer.appendChild(addBtn);
        return;
    }

    if (sectionId === "rewards" || sectionId === "magicItems") {
        const listKey = sectionId === "rewards" ? "rewardsList" : "generatedMagicItems";
        const itemLabel = sectionId === "rewards" ? "Reward" : "Magic Item";
        if (!Array.isArray(data[listKey])) {
            data[listKey] = [];
        }
        data[listKey].forEach(function (item, idx) {
            if (!item.image || typeof item.image !== "object") {
                item.image = defaultImageObject();
            }
            const card = document.createElement("div");
            card.className = "manual-item-card";
            const header = document.createElement("div");
            header.className = "manual-item-header";
            const titleEl = document.createElement("span");
            titleEl.className = "manual-item-title";
            titleEl.textContent = item.name || `${itemLabel} #${idx + 1}`;
            header.appendChild(titleEl);
            const rem = document.createElement("button");
            rem.type = "button";
            rem.className = "manual-remove-btn";
            rem.textContent = "Remove";
            rem.addEventListener("click", function () {
                data[listKey].splice(idx, 1);
                rerender();
            });
            header.appendChild(rem);
            card.appendChild(header);

            card.appendChild(createFieldGroup("Name", "text", item.name, function (v) {
                item.name = v;
            }));
            card.appendChild(createFieldGroup("Description", "textarea", item.description, function (v) {
                item.description = v;
            }));
            card.appendChild(createImageSubEditor(item.image, "Image Details"));
            manualFieldsContainer.appendChild(card);
        });
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "manual-add-btn";
        addBtn.textContent = `+ Add ${itemLabel}`;
        addBtn.addEventListener("click", function () {
            data[listKey].push({ name: `New ${itemLabel}`, description: "", image: defaultImageObject() });
            rerender();
        });
        manualFieldsContainer.appendChild(addBtn);
        return;
    }

    if (sectionId === "npcs") {
        if (!Array.isArray(data.mainCharacters)) {
            data.mainCharacters = [];
        }
        data.mainCharacters.forEach(function (npc, idx) {
            if (!npc.stats) { npc.stats = defaultStatBlock(); }
            if (!npc.image) { npc.image = defaultImageObject(); }
            const card = document.createElement("div");
            card.className = "manual-item-card";
            const header = document.createElement("div");
            header.className = "manual-item-header";
            const titleEl = document.createElement("span");
            titleEl.className = "manual-item-title";
            titleEl.textContent = npc.name || `NPC #${idx + 1}`;
            header.appendChild(titleEl);
            const rem = document.createElement("button");
            rem.type = "button";
            rem.className = "manual-remove-btn";
            rem.textContent = "Remove";
            rem.addEventListener("click", function () {
                data.mainCharacters.splice(idx, 1);
                rerender();
            });
            header.appendChild(rem);
            card.appendChild(header);

            const row1 = document.createElement("div");
            row1.className = "manual-grid-2";
            row1.appendChild(createFieldGroup("Name", "text", npc.name, function (v) { npc.name = v; }));
            row1.appendChild(createFieldGroup("Role", "text", npc.role, function (v) { npc.role = v; }));
            card.appendChild(row1);

            const row2 = document.createElement("div");
            row2.className = "manual-grid-2";
            row2.appendChild(createFieldGroup("Goal", "text", npc.goal, function (v) { npc.goal = v; }));
            row2.appendChild(createFieldGroup("Quirk", "text", npc.quirk, function (v) { npc.quirk = v; }));
            card.appendChild(row2);

            card.appendChild(createFieldGroup("Description", "textarea", npc.description, function (v) {
                npc.description = v;
            }));
            card.appendChild(createStatsSubEditor(npc.stats));
            card.appendChild(createImageSubEditor(npc.image, "Portrait Details"));
            manualFieldsContainer.appendChild(card);
        });
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "manual-add-btn";
        addBtn.textContent = "+ Add Main Character";
        addBtn.addEventListener("click", function () {
            data.mainCharacters.push({
                name: "New NPC",
                role: "Ally",
                goal: "",
                quirk: "",
                description: "",
                stats: defaultStatBlock(),
                image: defaultImageObject()
            });
            rerender();
        });
        manualFieldsContainer.appendChild(addBtn);
        return;
    }

    if (sectionId === "monsters") {
        if (!Array.isArray(data.monsters)) {
            data.monsters = [];
        }
        data.monsters.forEach(function (monster, idx) {
            if (!monster.stats) { monster.stats = defaultStatBlock(); }
            if (!monster.image) { monster.image = defaultImageObject(); }
            const card = document.createElement("div");
            card.className = "manual-item-card";
            const header = document.createElement("div");
            header.className = "manual-item-header";
            const titleEl = document.createElement("span");
            titleEl.className = "manual-item-title";
            titleEl.textContent = monster.name || `Monster #${idx + 1}`;
            header.appendChild(titleEl);
            const rem = document.createElement("button");
            rem.type = "button";
            rem.className = "manual-remove-btn";
            rem.textContent = "Remove";
            rem.addEventListener("click", function () {
                data.monsters.splice(idx, 1);
                rerender();
            });
            header.appendChild(rem);
            card.appendChild(header);

            card.appendChild(createFieldGroup("Name", "text", monster.name, function (v) { monster.name = v; }));
            card.appendChild(createFieldGroup("Traits", "textarea", monster.Traits, function (v) { monster.Traits = v; }));
            card.appendChild(createFieldGroup("Description", "textarea", monster.description, function (v) {
                monster.description = v;
            }));
            card.appendChild(createStatsSubEditor(monster.stats));
            card.appendChild(createImageSubEditor(monster.image, "Monster Image Details"));
            manualFieldsContainer.appendChild(card);
        });
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "manual-add-btn";
        addBtn.textContent = "+ Add Monster";
        addBtn.addEventListener("click", function () {
            data.monsters.push({
                name: "New Monster",
                Traits: "",
                description: "",
                stats: defaultStatBlock(),
                image: defaultImageObject()
            });
            rerender();
        });
        manualFieldsContainer.appendChild(addBtn);
        return;
    }

    if (sectionId === "player_characters") {
        if (!Array.isArray(data.playerCharacters)) {
            data.playerCharacters = [];
        }
        data.playerCharacters.forEach(function (pc, idx) {
            const card = document.createElement("div");
            card.className = "manual-item-card";
            const header = document.createElement("div");
            header.className = "manual-item-header";
            const titleEl = document.createElement("span");
            titleEl.className = "manual-item-title";
            titleEl.textContent = pc.name || `Player Character #${idx + 1}`;
            header.appendChild(titleEl);
            const rem = document.createElement("button");
            rem.type = "button";
            rem.className = "manual-remove-btn";
            rem.textContent = "Remove";
            rem.addEventListener("click", function () {
                data.playerCharacters.splice(idx, 1);
                rerender();
            });
            header.appendChild(rem);
            card.appendChild(header);

            renderSinglePlayerCharacterFields(card, pc, rerender);
            manualFieldsContainer.appendChild(card);
        });

        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "manual-add-btn";
        addBtn.textContent = "+ Add Player Character";
        addBtn.addEventListener("click", function () {
            data.playerCharacters.push({
                name: "New Hero",
                characterClass: "Fighter",
                level: 1,
                race: "Human",
                background: "Folk Hero",
                alignment: "Neutral Good",
                description: "",
                personalityTraits: "",
                ideals: "",
                bonds: "",
                flaws: "",
                stats: defaultStatBlock(),
                money: { goldPieces: 10, silverPieces: 0, copperPieces: 0 },
                skills: [],
                attacks: [],
                spells: [],
                equipment: [],
                features: [],
                proficienciesArmor: [],
                proficienciesWeapons: [],
                proficienciesTools: [],
                proficienciesLanguages: ["Common"],
                image: defaultImageObject()
            });
            rerender();
        });
        manualFieldsContainer.appendChild(addBtn);
    }
}

async function loadManualSectionData(sectionId) {
    clearEditError();
    manualFieldsContainer.textContent = "Loading section fields...";
    setSubmittingState(true, "Loading section data...");

    try {
        const response = await fetch(`/api/campaign/section/${encodeURIComponent(sectionId)}`, {
            headers: { Accept: "application/json" }
        });
        if (!response.ok) {
            throw new Error(await parseApiErrorResponse(response));
        }
        const payload = await response.json();
        manualDraftData = payload.data || {};
        manualLoadedSectionId = sectionId;
        renderManualSectionForm(sectionId, manualDraftData);
    } catch (error) {
        console.error("Error loading section for manual editing:", error);
        manualFieldsContainer.textContent = "";
        showEditError(`Unable to load section fields: ${error.message}`);
    } finally {
        setSubmittingState(false);
    }
}

function setSectionEditMode(mode) {
    const normalizedMode = mode === "manual" ? "manual" : "ai";
    sectionEditMode.value = normalizedMode;
    sectionEditModeTabs.forEach(function (tab) {
        const isActive = tab.getAttribute("data-section-edit-mode") === normalizedMode;
        tab.classList.toggle("active", isActive);
        tab.setAttribute("aria-selected", isActive ? "true" : "false");
    });

    const targetId = elementID.value;
    if (normalizedMode === "manual") {
        aiSectionEditFields.style.display = "none";
        manualSectionEditFields.style.display = "block";
        manualRegenerateImagesRow.style.display = IMAGE_SECTIONS.has(targetId) ? "flex" : "none";
        editModalContent.classList.add("modal-content-wide");
        submitEditBtn.textContent = "Save Manual Changes";
        editStatus.textContent = "Saving manual changes...";
        if (manualLoadedSectionId !== targetId || manualDraftData === null) {
            loadManualSectionData(targetId);
        }
    } else {
        aiSectionEditFields.style.display = "block";
        manualSectionEditFields.style.display = "none";
        editModalContent.classList.remove("modal-content-wide");
        submitEditBtn.textContent = "Submit Edit";
        editStatus.textContent = "Updating section...";
        promptInput.focus();
    }
    clearEditError();
}

function openEditModal(sectionId, sectionLabel) {
    elementID.value = sectionId;
    modalSectionTitle.textContent = sectionLabel ? `Edit Section: ${sectionLabel}` : "Edit Section";
    promptInput.value = "";
    manualDraftData = null;
    manualLoadedSectionId = null;
    manualFieldsContainer.textContent = "";
    manualRegenerateImages.checked = false;
    clearEditError();
    setSubmittingState(false);
    modal.style.display = "block";
    modal.setAttribute("aria-hidden", "false");
    setSectionEditMode("ai");
}

function closeEditModal(skipRestoreFocus) {
    if (isSubmittingEdit) {
        return;
    }
    modal.style.display = "none";
    modal.setAttribute("aria-hidden", "true");
    editModalContent.classList.remove("modal-content-wide");
    clearEditError();
    if (!skipRestoreFocus) {
        restoreLastModalTrigger();
    } else {
        lastModalTrigger = null;
    }
}

// Delegated click handler so replaced sections remain editable
document.addEventListener("click", function (event) {
    const editButton = event.target.closest(".edit-section-btn");
    if (!editButton) {
        return;
    }
    const sectionId = editButton.getAttribute("data-section-id");
    const sectionLabel = editButton.getAttribute("data-section-label");
    if (sectionId) {
        lastModalTrigger = editButton;
        openEditModal(sectionId, sectionLabel);
    }
});

sectionEditModeTabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
        if (isSubmittingEdit) {
            return;
        }
        setSectionEditMode(tab.getAttribute("data-section-edit-mode"));
    });
});

closeModalBtn.addEventListener("click", function () { closeEditModal(false); });
cancelEditBtn.addEventListener("click", function () { closeEditModal(false); });

// Close modal when clicking backdrop outside modal-content
window.addEventListener("click", function (event) {
    if (event.target === modal) {
        closeEditModal(false);
    }
});

// Close modal on Escape key
document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && modal.style.display === "block") {
        closeEditModal(false);
    }
});

editForm.addEventListener("submit", async function (event) {
    event.preventDefault();

    const targetId = elementID.value;
    const mode = sectionEditMode.value === "manual" ? "manual" : "ai";

    if (mode === "ai") {
        const promptText = promptInput.value.trim();
        if (!promptText) {
            showEditError("Please describe the changes you want.");
            promptInput.focus();
            return;
        }

        clearEditError();
        setSubmittingState(true, "Updating section with AI...");

        try {
            const response = await fetch("/api/edit/campaign", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "Accept": "text/html"
                },
                body: JSON.stringify({
                    elementID: targetId,
                    prompt: promptText
                })
            });

            if (!response.ok) {
                throw new Error(await parseApiErrorResponse(response));
            }

            const responseData = await response.text();
            const targetElement = document.getElementById(targetId);
            if (!targetElement) {
                throw new Error(`Could not find section '${targetId}' on page.`);
            }

            targetElement.outerHTML = responseData;
            setSubmittingState(false);
            closeEditModal(true);
            focusEditedTarget(document.getElementById(targetId), { block: "start" });
        } catch (error) {
            console.error("Error editing campaign section:", error);
            showEditError(`Unable to update section: ${error.message}`);
        } finally {
            if (isSubmittingEdit) {
                setSubmittingState(false);
            }
        }
        return;
    }

    if (!manualDraftData) {
        showEditError("Section fields have not finished loading yet.");
        return;
    }

    clearEditError();
    setSubmittingState(
        true,
        manualRegenerateImages.checked
            ? "Saving changes and regenerating updated images..."
            : "Saving manual changes..."
    );

    try {
        const response = await fetch("/api/edit/campaign/manual", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "text/html"
            },
            body: JSON.stringify({
                elementID: targetId,
                data: manualDraftData,
                regenerateImages: Boolean(manualRegenerateImages.checked)
            })
        });

        if (!response.ok) {
            throw new Error(await parseApiErrorResponse(response));
        }

        const responseData = await response.text();
        const targetElement = document.getElementById(targetId);
        if (!targetElement) {
            throw new Error(`Could not find section '${targetId}' on page.`);
        }

        targetElement.outerHTML = responseData;
        setSubmittingState(false);
        closeEditModal(true);
        focusEditedTarget(document.getElementById(targetId), { block: "start" });
    } catch (error) {
        console.error("Error saving manual section edit:", error);
        showEditError(`Unable to save manual edit: ${error.message}`);
    } finally {
        if (isSubmittingEdit) {
            setSubmittingState(false);
        }
    }
});

// Interactive Main Plot Step Subsection Editor
const subsectionModal = document.getElementById("subsectionModal");
const subsectionForm = document.getElementById("subsectionForm");
const subsectionStepIndex = document.getElementById("subsectionStepIndex");
const subsectionMode = document.getElementById("subsectionMode");
const subsectionModalTitle = document.getElementById("subsectionModalTitle");
const manualSubsectionFields = document.getElementById("manualSubsectionFields");
const aiSubsectionFields = document.getElementById("aiSubsectionFields");
const subsectionTitleInput = document.getElementById("subsectionTitle");
const subsectionDescriptionInput = document.getElementById("subsectionDescription");
const subsectionPromptInput = document.getElementById("subsectionPrompt");
const closeSubsectionModalBtn = document.getElementById("closeSubsectionModal");
const cancelSubsectionBtn = document.getElementById("cancelSubsection");
const submitSubsectionBtn = document.getElementById("submitSubsection");
const subsectionError = document.getElementById("subsectionError");
const subsectionStatus = document.getElementById("subsectionStatus");
const subsectionModeTabs = subsectionModal.querySelectorAll(".mode-tab");

let isSubmittingSubsection = false;

function showSubsectionError(message) {
    subsectionError.textContent = message;
    subsectionError.style.display = "block";
}

function clearSubsectionError() {
    subsectionError.textContent = "";
    subsectionError.style.display = "none";
}

function setSubsectionMode(mode) {
    const normalizedMode = mode === "ai" ? "ai" : "manual";
    subsectionMode.value = normalizedMode;
    subsectionModeTabs.forEach(function (tab) {
        const isActive = tab.getAttribute("data-subsection-mode") === normalizedMode;
        tab.classList.toggle("active", isActive);
        tab.setAttribute("aria-selected", isActive ? "true" : "false");
    });

    if (normalizedMode === "ai") {
        manualSubsectionFields.style.display = "none";
        aiSubsectionFields.style.display = "block";
        submitSubsectionBtn.textContent = "Generate & Add";
        subsectionStatus.textContent = "Generating subsection...";
        subsectionPromptInput.focus();
    } else {
        manualSubsectionFields.style.display = "block";
        aiSubsectionFields.style.display = "none";
        submitSubsectionBtn.textContent = "Add Subsection";
        subsectionStatus.textContent = "Adding subsection...";
        subsectionTitleInput.focus();
    }
    clearSubsectionError();
}

function setSubsectionSubmittingState(submitting) {
    isSubmittingSubsection = submitting;
    submitSubsectionBtn.disabled = submitting;
    cancelSubsectionBtn.disabled = submitting;
    closeSubsectionModalBtn.disabled = submitting;
    subsectionModeTabs.forEach(function (tab) {
        tab.disabled = submitting;
    });
    subsectionStatus.style.display = submitting ? "block" : "none";
}

function openSubsectionModal(stepIndex, stepTitle) {
    subsectionStepIndex.value = String(stepIndex);
    subsectionModalTitle.textContent = stepTitle
        ? `Add Subsection: ${stepTitle}`
        : "Add Subsection";
    subsectionTitleInput.value = "";
    subsectionDescriptionInput.value = "";
    subsectionPromptInput.value = "";
    clearSubsectionError();
    setSubsectionSubmittingState(false);
    subsectionModal.style.display = "block";
    subsectionModal.setAttribute("aria-hidden", "false");
    setSubsectionMode("ai");
}

function closeSubsectionModal(skipRestoreFocus) {
    if (isSubmittingSubsection) {
        return;
    }
    subsectionModal.style.display = "none";
    subsectionModal.setAttribute("aria-hidden", "true");
    clearSubsectionError();
    if (!skipRestoreFocus) {
        restoreLastModalTrigger();
    } else {
        lastModalTrigger = null;
    }
}

// Delegated click handler so replaced #mainplot sections keep working
document.addEventListener("click", function (event) {
    const addBtn = event.target.closest(".add-subsection-btn");
    if (!addBtn) {
        return;
    }
    const rawIndex = addBtn.getAttribute("data-step-index");
    const parsedIndex = Number.parseInt(rawIndex, 10);
    if (Number.isNaN(parsedIndex)) {
        return;
    }
    const stepItem = addBtn.closest(".plot-step");
    const heading = stepItem ? stepItem.querySelector("h3") : null;
    const stepTitle =
        (heading && heading.textContent.trim()) ||
        addBtn.getAttribute("data-step-title") ||
        "";
    lastModalTrigger = addBtn;
    openSubsectionModal(parsedIndex, stepTitle);
});

subsectionModeTabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
        if (isSubmittingSubsection) {
            return;
        }
        setSubsectionMode(tab.getAttribute("data-subsection-mode"));
    });
});

closeSubsectionModalBtn.addEventListener("click", function () { closeSubsectionModal(false); });
cancelSubsectionBtn.addEventListener("click", function () { closeSubsectionModal(false); });

window.addEventListener("click", function (event) {
    if (event.target === subsectionModal) {
        closeSubsectionModal(false);
    }
});

document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && subsectionModal.style.display === "block") {
        closeSubsectionModal(false);
    }
});

subsectionForm.addEventListener("submit", async function (event) {
    event.preventDefault();

    const stepIndex = Number.parseInt(subsectionStepIndex.value, 10);
    const mode = subsectionMode.value === "ai" ? "ai" : "manual";
    const payload = { stepIndex: stepIndex, mode: mode };

    if (mode === "manual") {
        const title = subsectionTitleInput.value.trim();
        const description = subsectionDescriptionInput.value.trim();
        if (!title) {
            showSubsectionError("Please enter a subsection title.");
            subsectionTitleInput.focus();
            return;
        }
        if (!description) {
            showSubsectionError("Please enter a subsection description.");
            subsectionDescriptionInput.focus();
            return;
        }
        payload.title = title;
        payload.description = description;
    } else {
        const promptText = subsectionPromptInput.value.trim();
        if (!promptText) {
            showSubsectionError("Please describe the subsection you want generated.");
            subsectionPromptInput.focus();
            return;
        }
        payload.prompt = promptText;
    }

    clearSubsectionError();
    setSubsectionSubmittingState(true);

    try {
        const response = await fetch("/api/mainplot/subsection", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "text/html"
            },
            body: JSON.stringify(payload)
        });

        if (!response.ok) {
            throw new Error(await parseApiErrorResponse(response));
        }

        const responseData = await response.text();
        const targetElement = document.getElementById("mainplot");
        if (!targetElement) {
            throw new Error("Could not find section 'mainplot' on page.");
        }

        targetElement.outerHTML = responseData;
        setSubsectionSubmittingState(false);
        closeSubsectionModal(true);
        const updatedStep = document.querySelector(`#mainplot .plot-step[data-step-index="${stepIndex}"]`);
        const stepSubs = updatedStep ? updatedStep.querySelectorAll(".plot-subsection") : [];
        const focusTarget =
            (stepSubs.length ? stepSubs[stepSubs.length - 1] : null) ||
            updatedStep ||
            document.getElementById("mainplot");
        focusEditedTarget(focusTarget, { block: "center" });
    } catch (error) {
        console.error("Error adding plot subsection:", error);
        showSubsectionError(`Unable to add subsection: ${error.message}`);
    } finally {
        if (isSubmittingSubsection) {
            setSubsectionSubmittingState(false);
        }
    }
});

// Interactive Main Plot Step & Subsection Item Editor
const editPlotItemModal = document.getElementById("editPlotItemModal");
const editPlotItemForm = document.getElementById("editPlotItemForm");
const editPlotStepIndex = document.getElementById("editPlotStepIndex");
const editPlotSubsectionIndex = document.getElementById("editPlotSubsectionIndex");
const editPlotMode = document.getElementById("editPlotMode");
const editPlotItemModalTitle = document.getElementById("editPlotItemModalTitle");
const manualEditPlotFields = document.getElementById("manualEditPlotFields");
const aiEditPlotFields = document.getElementById("aiEditPlotFields");
const editPlotTitleInput = document.getElementById("editPlotTitle");
const editPlotDescriptionInput = document.getElementById("editPlotDescription");
const editPlotPromptInput = document.getElementById("editPlotPrompt");
const closeEditPlotItemModalBtn = document.getElementById("closeEditPlotItemModal");
const cancelEditPlotItemBtn = document.getElementById("cancelEditPlotItem");
const submitEditPlotItemBtn = document.getElementById("submitEditPlotItem");
const editPlotError = document.getElementById("editPlotError");
const editPlotStatus = document.getElementById("editPlotStatus");
const editPlotModeTabs = editPlotItemModal.querySelectorAll(".edit-plot-mode-tab");

let isSubmittingEditPlotItem = false;

function showEditPlotError(message) {
    editPlotError.textContent = message;
    editPlotError.style.display = "block";
}

function clearEditPlotError() {
    editPlotError.textContent = "";
    editPlotError.style.display = "none";
}

function setEditPlotMode(mode) {
    const normalizedMode = mode === "ai" ? "ai" : "manual";
    editPlotMode.value = normalizedMode;
    editPlotModeTabs.forEach(function (tab) {
        const isActive = tab.getAttribute("data-edit-plot-mode") === normalizedMode;
        tab.classList.toggle("active", isActive);
        tab.setAttribute("aria-selected", isActive ? "true" : "false");
    });

    if (normalizedMode === "ai") {
        manualEditPlotFields.style.display = "none";
        aiEditPlotFields.style.display = "block";
        submitEditPlotItemBtn.textContent = "Update with AI";
        editPlotStatus.textContent = "Updating with AI...";
        editPlotPromptInput.focus();
    } else {
        manualEditPlotFields.style.display = "block";
        aiEditPlotFields.style.display = "none";
        submitEditPlotItemBtn.textContent = "Save Changes";
        editPlotStatus.textContent = "Saving changes...";
        editPlotTitleInput.focus();
    }
    clearEditPlotError();
}

function setEditPlotSubmittingState(submitting) {
    isSubmittingEditPlotItem = submitting;
    submitEditPlotItemBtn.disabled = submitting;
    cancelEditPlotItemBtn.disabled = submitting;
    closeEditPlotItemModalBtn.disabled = submitting;
    editPlotModeTabs.forEach(function (tab) {
        tab.disabled = submitting;
    });
    editPlotStatus.style.display = submitting ? "block" : "none";
}

function openEditPlotItemModal(stepIndex, subsectionIndex, currentTitle, currentDescription) {
    editPlotStepIndex.value = String(stepIndex);
    editPlotSubsectionIndex.value =
        subsectionIndex === null || subsectionIndex === undefined ? "" : String(subsectionIndex);
    const kindLabel =
        subsectionIndex === null || subsectionIndex === undefined ? "Edit Step" : "Edit Subsection";
    editPlotItemModalTitle.textContent = currentTitle
        ? `${kindLabel}: ${currentTitle}`
        : kindLabel;
    editPlotTitleInput.value = currentTitle || "";
    editPlotDescriptionInput.value = currentDescription || "";
    editPlotPromptInput.value = "";
    clearEditPlotError();
    setEditPlotSubmittingState(false);
    editPlotItemModal.style.display = "block";
    editPlotItemModal.setAttribute("aria-hidden", "false");
    setEditPlotMode("ai");
}

function closeEditPlotItemModal(skipRestoreFocus) {
    if (isSubmittingEditPlotItem) {
        return;
    }
    editPlotItemModal.style.display = "none";
    editPlotItemModal.setAttribute("aria-hidden", "true");
    clearEditPlotError();
    if (!skipRestoreFocus) {
        restoreLastModalTrigger();
    } else {
        lastModalTrigger = null;
    }
}

// Delegated click handler so replaced #mainplot sections stay editable
document.addEventListener("click", function (event) {
    const editBtn = event.target.closest(".edit-plot-item-btn");
    if (!editBtn) {
        return;
    }
    const rawStepIndex = editBtn.getAttribute("data-step-index");
    const parsedStepIndex = Number.parseInt(rawStepIndex, 10);
    if (Number.isNaN(parsedStepIndex)) {
        return;
    }

    const rawSubIndex = editBtn.getAttribute("data-subsection-index");
    const isSubsection = rawSubIndex !== null && rawSubIndex !== "";
    const parsedSubIndex = isSubsection ? Number.parseInt(rawSubIndex, 10) : null;
    if (isSubsection && Number.isNaN(parsedSubIndex)) {
        return;
    }

    function extractPlotDescriptionText(descEl, containerEl, headerSelector) {
        if (descEl) {
            const rawText = (descEl.innerText || descEl.textContent || "").trim();
            if (rawText) {
                return rawText;
            }
        }
        if (containerEl) {
            const parts = [];
            Array.from(containerEl.children).forEach(function (child) {
                if (
                    child.matches(headerSelector) ||
                    child.classList.contains("plot-subsections") ||
                    child.classList.contains("plot-media-gallery")
                ) {
                    return;
                }
                const chunk = (child.innerText || child.textContent || "").trim();
                if (chunk) {
                    parts.push(chunk);
                }
            });
            return parts.join("\n\n");
        }
        return "";
    }

    let currentTitle = "";
    let currentDescription = "";
    if (isSubsection) {
        const subItem = editBtn.closest(".plot-subsection");
        const heading = subItem ? subItem.querySelector("h4") : null;
        const desc = subItem ? subItem.querySelector(".plot-subsection-description") : null;
        currentTitle =
            (heading && heading.textContent.trim()) ||
            editBtn.getAttribute("data-subsection-title") ||
            "";
        currentDescription = extractPlotDescriptionText(desc, subItem, ".plot-subsection-header");
    } else {
        const stepItem = editBtn.closest(".plot-step");
        const heading = stepItem ? stepItem.querySelector("h3") : null;
        const desc = stepItem ? stepItem.querySelector(".plot-step-description") : null;
        currentTitle =
            (heading && heading.textContent.trim()) ||
            editBtn.getAttribute("data-step-title") ||
            "";
        currentDescription = extractPlotDescriptionText(desc, stepItem, ".plot-step-header");
    }

    lastModalTrigger = editBtn;
    openEditPlotItemModal(parsedStepIndex, parsedSubIndex, currentTitle, currentDescription);
});

editPlotModeTabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
        if (isSubmittingEditPlotItem) {
            return;
        }
        setEditPlotMode(tab.getAttribute("data-edit-plot-mode"));
    });
});

closeEditPlotItemModalBtn.addEventListener("click", function () { closeEditPlotItemModal(false); });
cancelEditPlotItemBtn.addEventListener("click", function () { closeEditPlotItemModal(false); });

window.addEventListener("click", function (event) {
    if (event.target === editPlotItemModal) {
        closeEditPlotItemModal(false);
    }
});

document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && editPlotItemModal.style.display === "block") {
        closeEditPlotItemModal(false);
    }
});

editPlotItemForm.addEventListener("submit", async function (event) {
    event.preventDefault();

    const stepIndex = Number.parseInt(editPlotStepIndex.value, 10);
    const rawSubIndex = editPlotSubsectionIndex.value;
    const subsectionIndex = rawSubIndex === "" ? null : Number.parseInt(rawSubIndex, 10);
    const mode = editPlotMode.value === "ai" ? "ai" : "manual";
    const payload = {
        stepIndex: stepIndex,
        subsectionIndex: subsectionIndex,
        mode: mode
    };

    if (mode === "manual") {
        const title = editPlotTitleInput.value.trim();
        const description = editPlotDescriptionInput.value.trim();
        if (!title) {
            showEditPlotError("Please enter a title.");
            editPlotTitleInput.focus();
            return;
        }
        if (!description) {
            showEditPlotError("Please enter a description.");
            editPlotDescriptionInput.focus();
            return;
        }
        payload.title = title;
        payload.description = description;
    } else {
        const promptText = editPlotPromptInput.value.trim();
        if (!promptText) {
            showEditPlotError("Please describe the changes you want.");
            editPlotPromptInput.focus();
            return;
        }
        payload.prompt = promptText;
    }

    clearEditPlotError();
    setEditPlotSubmittingState(true);

    try {
        const response = await fetch("/api/mainplot/edit-item", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "text/html"
            },
            body: JSON.stringify(payload)
        });

        if (!response.ok) {
            throw new Error(await parseApiErrorResponse(response));
        }

        const responseData = await response.text();
        const targetElement = document.getElementById("mainplot");
        if (!targetElement) {
            throw new Error("Could not find section 'mainplot' on page.");
        }

        targetElement.outerHTML = responseData;
        setEditPlotSubmittingState(false);
        closeEditPlotItemModal(true);
        const focusTarget =
            subsectionIndex !== null
                ? document.querySelector(
                      `#mainplot .plot-subsection[data-step-index="${stepIndex}"][data-subsection-index="${subsectionIndex}"]`
                  )
                : document.querySelector(`#mainplot .plot-step[data-step-index="${stepIndex}"]`);
        focusEditedTarget(focusTarget || document.getElementById("mainplot"), {
            block: subsectionIndex !== null ? "center" : "start"
        });
    } catch (error) {
        console.error("Error updating plot item:", error);
        showEditPlotError(`Unable to update item: ${error.message}`);
    } finally {
        if (isSubmittingEditPlotItem) {
            setEditPlotSubmittingState(false);
        }
    }
});

// Story Consistency Checker & Rectifier
const consistencyButton = document.getElementById("consistency-button");
const consistencyModal = document.getElementById("consistencyModal");
const closeConsistencyModalBtn = document.getElementById("closeConsistencyModal");
const cancelConsistencyBtn = document.getElementById("cancelConsistencyBtn");
const consistencyFocusNote = document.getElementById("consistencyFocusNote");
const scanConsistencyBtn = document.getElementById("scanConsistencyBtn");
const rectifyConsistencyBtn = document.getElementById("rectifyConsistencyBtn");
const consistencyError = document.getElementById("consistencyError");
const consistencyStatus = document.getElementById("consistencyStatus");
const consistencySuccess = document.getElementById("consistencySuccess");
const consistencyResults = document.getElementById("consistencyResults");
const consistencySummary = document.getElementById("consistencySummary");
const consistencyList = document.getElementById("consistencyList");
const rectifyControls = document.getElementById("rectifyControls");
const rectifyGuidance = document.getElementById("rectifyGuidance");

let isConsistencyBusy = false;
let detectedInconsistencies = [];

function showConsistencyError(message) {
    consistencyError.textContent = message;
    consistencyError.style.display = "block";
}

function clearConsistencyMessages() {
    consistencyError.textContent = "";
    consistencyError.style.display = "none";
    consistencySuccess.textContent = "";
    consistencySuccess.style.display = "none";
}

function setConsistencyBusyState(busy, statusText) {
    isConsistencyBusy = busy;
    scanConsistencyBtn.disabled = busy;
    rectifyConsistencyBtn.disabled = busy;
    cancelConsistencyBtn.disabled = busy;
    closeConsistencyModalBtn.disabled = busy;
    if (statusText) {
        consistencyStatus.textContent = statusText;
    }
    consistencyStatus.style.display = busy ? "block" : "none";
}

function renderConsistencyItems(items) {
    consistencyList.textContent = "";
    detectedInconsistencies = Array.isArray(items) ? items : [];

    if (detectedInconsistencies.length === 0) {
        rectifyControls.style.display = "none";
        rectifyConsistencyBtn.style.display = "none";
        return;
    }

    detectedInconsistencies.forEach(function (item, idx) {
        const wrapper = document.createElement("label");
        wrapper.className = "consistency-item";

        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = true;
        checkbox.setAttribute("data-inconsistency-index", String(idx));
        wrapper.appendChild(checkbox);

        const body = document.createElement("div");
        body.className = "consistency-item-body";

        const header = document.createElement("div");
        header.className = "consistency-item-header";

        const severity = (item.severity || "medium").toLowerCase();
        const badge = document.createElement("span");
        badge.className = `severity-badge severity-${severity}`;
        badge.textContent = severity;
        header.appendChild(badge);

        const title = document.createElement("span");
        title.className = "consistency-item-title";
        title.textContent = item.title || `Issue ${idx + 1}`;
        header.appendChild(title);
        body.appendChild(header);

        const desc = document.createElement("p");
        desc.className = "consistency-item-desc";
        desc.textContent = item.description || "";
        body.appendChild(desc);

        if (item.suggestedFix) {
            const fix = document.createElement("p");
            fix.className = "consistency-item-fix";
            fix.textContent = `Suggested fix: ${item.suggestedFix}`;
            body.appendChild(fix);
        }

        const labels = item.affectedSectionLabels || item.affectedSections || [];
        if (labels.length > 0) {
            const pills = document.createElement("div");
            pills.className = "consistency-sections";
            labels.forEach(function (label) {
                const pill = document.createElement("span");
                pill.className = "section-pill";
                pill.textContent = label;
                pills.appendChild(pill);
            });
            body.appendChild(pills);
        }

        wrapper.appendChild(body);
        consistencyList.appendChild(wrapper);
    });

    rectifyControls.style.display = "block";
    rectifyConsistencyBtn.style.display = "inline-block";
}

function openConsistencyModal() {
    clearConsistencyMessages();
    setConsistencyBusyState(false);
    consistencyModal.style.display = "block";
    consistencyModal.setAttribute("aria-hidden", "false");
    consistencyFocusNote.focus();
}

function closeConsistencyModal() {
    if (isConsistencyBusy) {
        return;
    }
    consistencyModal.style.display = "none";
    consistencyModal.setAttribute("aria-hidden", "true");
    clearConsistencyMessages();
}

if (consistencyButton && consistencyModal) {
    consistencyButton.addEventListener("click", openConsistencyModal);
    closeConsistencyModalBtn.addEventListener("click", closeConsistencyModal);
    cancelConsistencyBtn.addEventListener("click", closeConsistencyModal);

    window.addEventListener("click", function (event) {
        if (event.target === consistencyModal) {
            closeConsistencyModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && consistencyModal.style.display === "block") {
            closeConsistencyModal();
        }
    });

    scanConsistencyBtn.addEventListener("click", async function () {
        clearConsistencyMessages();
        consistencyResults.style.display = "none";
        setConsistencyBusyState(true, "Scanning campaign for story inconsistencies...");

        try {
            const response = await fetch("/api/campaign/consistency/check", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "Accept": "application/json"
                },
                body: JSON.stringify({
                    focusNote: consistencyFocusNote.value.trim()
                })
            });

            if (!response.ok) {
                throw new Error(await parseApiErrorResponse(response));
            }

            const report = await response.json();
            consistencySummary.textContent = report.summary || "";
            renderConsistencyItems(report.inconsistencies || []);
            consistencyResults.style.display = "block";
        } catch (error) {
            console.error("Error scanning story consistency:", error);
            showConsistencyError(`Unable to scan campaign: ${error.message}`);
        } finally {
            setConsistencyBusyState(false);
        }
    });

    rectifyConsistencyBtn.addEventListener("click", async function () {
        const checkedBoxes = consistencyList.querySelectorAll('input[type="checkbox"]:checked');
        const selected = [];
        checkedBoxes.forEach(function (box) {
            const idx = Number.parseInt(box.getAttribute("data-inconsistency-index"), 10);
            if (!Number.isNaN(idx) && detectedInconsistencies[idx]) {
                selected.push(detectedInconsistencies[idx]);
            }
        });

        if (selected.length === 0) {
            showConsistencyError("Select at least one inconsistency to rectify.");
            return;
        }

        clearConsistencyMessages();
        setConsistencyBusyState(true, "Rectifying selected story inconsistencies across sections...");

        try {
            const response = await fetch("/api/campaign/consistency/rectify", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "Accept": "application/json"
                },
                body: JSON.stringify({
                    inconsistencies: selected,
                    guidance: rectifyGuidance.value.trim()
                })
            });

            if (!response.ok) {
                throw new Error(await parseApiErrorResponse(response));
            }

            const result = await response.json();
            const updatedSections = result.updatedSections || {};
            Object.keys(updatedSections).forEach(function (sectionId) {
                const targetElement = document.getElementById(sectionId);
                if (targetElement) {
                    targetElement.outerHTML = updatedSections[sectionId];
                }
            });

            consistencySuccess.textContent =
                result.summary || "Selected story inconsistencies have been rectified.";
            consistencySuccess.style.display = "block";
            consistencyResults.style.display = "none";
            rectifyConsistencyBtn.style.display = "none";
            rectifyGuidance.value = "";
            detectedInconsistencies = [];
        } catch (error) {
            console.error("Error rectifying story inconsistencies:", error);
            showConsistencyError(`Unable to rectify inconsistencies: ${error.message}`);
        } finally {
            setConsistencyBusyState(false);
        }
    });
}

// Delegated click handler for generating missing Player Character sheets to match partySize
document.addEventListener("click", async function (event) {
    const syncBtn = event.target.closest(".sync-party-btn");
    if (!syncBtn || syncBtn.disabled) {
        return;
    }

    const rawPartySize = syncBtn.getAttribute("data-party-size");
    const parsedPartySize = rawPartySize ? Number.parseInt(rawPartySize, 10) : null;
    const statusEl = document.getElementById("syncPartyStatus");
    const errorEl = document.getElementById("syncPartyError");

    syncBtn.disabled = true;
    if (errorEl) {
        errorEl.textContent = "";
        errorEl.style.display = "none";
    }
    if (statusEl) {
        statusEl.textContent = "Generating missing player character sheets and portraits...";
        statusEl.style.display = "block";
    }

    try {
        const body =
            parsedPartySize && !Number.isNaN(parsedPartySize)
                ? { partySize: parsedPartySize }
                : {};
        const response = await fetch("/api/campaign/player-characters/sync", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "text/html"
            },
            body: JSON.stringify(body)
        });

        if (!response.ok) {
            throw new Error(await parseApiErrorResponse(response));
        }

        const responseData = await response.text();
        const targetElement = document.getElementById("player_characters");
        if (!targetElement) {
            throw new Error("Could not find section 'player_characters' on page.");
        }
        targetElement.outerHTML = responseData;
        focusEditedTarget(document.getElementById("player_characters"), { block: "start" });
    } catch (error) {
        console.error("Error generating missing player character sheets:", error);
        syncBtn.disabled = false;
        if (statusEl) {
            statusEl.style.display = "none";
        }
        if (errorEl) {
            errorEl.textContent = `Unable to generate missing character sheets: ${error.message}`;
            errorEl.style.display = "block";
        }
    }
});

// Interactive Main Plot Step Maps & Images Modal
const plotMediaModal = document.getElementById("plotMediaModal");
const plotMediaForm = document.getElementById("plotMediaForm");
const plotMediaStepIndex = document.getElementById("plotMediaStepIndex");
const plotMediaKind = document.getElementById("plotMediaKind");
const plotMediaMode = document.getElementById("plotMediaMode");
const plotMediaModalTitle = document.getElementById("plotMediaModalTitle");
const plotMediaTitleInput = document.getElementById("plotMediaTitle");
const aiPlotMediaFields = document.getElementById("aiPlotMediaFields");
const urlPlotMediaFields = document.getElementById("urlPlotMediaFields");
const plotMediaPromptInput = document.getElementById("plotMediaPrompt");
const plotMediaUrlInput = document.getElementById("plotMediaUrl");
const plotMediaDescriptionInput = document.getElementById("plotMediaDescription");
const closePlotMediaModalBtn = document.getElementById("closePlotMediaModal");
const cancelPlotMediaBtn = document.getElementById("cancelPlotMedia");
const submitPlotMediaBtn = document.getElementById("submitPlotMedia");
const plotMediaError = document.getElementById("plotMediaError");
const plotMediaStatus = document.getElementById("plotMediaStatus");
const plotMediaKindTabs = plotMediaModal
    ? plotMediaModal.querySelectorAll(".plot-media-kind-tab")
    : [];
const plotMediaModeTabs = plotMediaModal
    ? plotMediaModal.querySelectorAll(".plot-media-mode-tab")
    : [];

let isSubmittingPlotMedia = false;

function showPlotMediaError(message) {
    plotMediaError.textContent = message;
    plotMediaError.style.display = "block";
}

function clearPlotMediaError() {
    plotMediaError.textContent = "";
    plotMediaError.style.display = "none";
}

function setPlotMediaKind(kind) {
    const normalized = kind === "image" ? "image" : "map";
    plotMediaKind.value = normalized;
    plotMediaKindTabs.forEach(function (tab) {
        const active = tab.getAttribute("data-plot-media-kind") === normalized;
        tab.classList.toggle("active", active);
        tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    if (normalized === "map") {
        plotMediaTitleInput.placeholder = "e.g., Sunken Crypt Battle Map";
        plotMediaPromptInput.placeholder =
            "e.g., Top-down dungeon crypt with flooded corridors, stone pillars, and central altar...";
    } else {
        plotMediaTitleInput.placeholder = "e.g., The Fog-Shrouded Manor Gates";
        plotMediaPromptInput.placeholder =
            "e.g., Rusted gothic iron gates at dusk surrounded by twisted briars and lantern mist...";
    }
}

function setPlotMediaMode(mode) {
    const normalized = mode === "url" ? "url" : "ai";
    plotMediaMode.value = normalized;
    plotMediaModeTabs.forEach(function (tab) {
        const active = tab.getAttribute("data-plot-media-mode") === normalized;
        tab.classList.toggle("active", active);
        tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    if (normalized === "url") {
        aiPlotMediaFields.style.display = "none";
        urlPlotMediaFields.style.display = "block";
        submitPlotMediaBtn.textContent = "Add Map / Image";
        plotMediaStatus.textContent = "Saving map / image...";
        plotMediaUrlInput.focus();
    } else {
        aiPlotMediaFields.style.display = "block";
        urlPlotMediaFields.style.display = "none";
        submitPlotMediaBtn.textContent = "Generate & Add";
        plotMediaStatus.textContent = "Generating image with AI...";
        plotMediaPromptInput.focus();
    }
    clearPlotMediaError();
}

function setPlotMediaSubmittingState(submitting) {
    isSubmittingPlotMedia = submitting;
    submitPlotMediaBtn.disabled = submitting;
    cancelPlotMediaBtn.disabled = submitting;
    closePlotMediaModalBtn.disabled = submitting;
    plotMediaKindTabs.forEach(function (tab) {
        tab.disabled = submitting;
    });
    plotMediaModeTabs.forEach(function (tab) {
        tab.disabled = submitting;
    });
    plotMediaStatus.style.display = submitting ? "block" : "none";
}

function openPlotMediaModal(stepIndex, stepTitle) {
    plotMediaStepIndex.value = String(stepIndex);
    plotMediaModalTitle.textContent = stepTitle
        ? `Add Map / Image: ${stepTitle}`
        : "Add Map or Image";
    plotMediaTitleInput.value = "";
    plotMediaPromptInput.value = "";
    plotMediaUrlInput.value = "";
    plotMediaDescriptionInput.value = "";
    clearPlotMediaError();
    setPlotMediaSubmittingState(false);
    plotMediaModal.style.display = "block";
    plotMediaModal.setAttribute("aria-hidden", "false");
    setPlotMediaKind("map");
    setPlotMediaMode("ai");
}

function closePlotMediaModal(skipRestoreFocus) {
    if (isSubmittingPlotMedia) {
        return;
    }
    plotMediaModal.style.display = "none";
    plotMediaModal.setAttribute("aria-hidden", "true");
    clearPlotMediaError();
    if (!skipRestoreFocus) {
        restoreLastModalTrigger();
    } else {
        lastModalTrigger = null;
    }
}

if (plotMediaModal && plotMediaForm) {
    document.addEventListener("click", function (event) {
        const addMediaBtn = event.target.closest(".add-plot-media-btn");
        if (addMediaBtn) {
            const parsedIndex = Number.parseInt(addMediaBtn.getAttribute("data-step-index"), 10);
            if (Number.isNaN(parsedIndex)) {
                return;
            }
            const stepItem = addMediaBtn.closest(".plot-step");
            const heading = stepItem ? stepItem.querySelector("h3") : null;
            const stepTitle =
                (heading && heading.textContent.trim()) ||
                addMediaBtn.getAttribute("data-step-title") ||
                "";
            lastModalTrigger = addMediaBtn;
            openPlotMediaModal(parsedIndex, stepTitle);
            return;
        }

        const removeBtn = event.target.closest(".remove-plot-media-btn");
        if (removeBtn) {
            const stepIdx = Number.parseInt(removeBtn.getAttribute("data-step-index"), 10);
            const mediaIdx = Number.parseInt(removeBtn.getAttribute("data-media-index"), 10);
            if (Number.isNaN(stepIdx) || Number.isNaN(mediaIdx)) {
                return;
            }
            const mediaTitle = removeBtn.getAttribute("data-media-title") || "this item";
            if (!window.confirm(`Remove "${mediaTitle}" from this plot step?`)) {
                return;
            }
            removeBtn.disabled = true;
            fetch("/api/mainplot/media", {
                method: "DELETE",
                headers: {
                    "Content-Type": "application/json",
                    "Accept": "text/html"
                },
                body: JSON.stringify({ stepIndex: stepIdx, mediaIndex: mediaIdx })
            })
                .then(async function (response) {
                    if (!response.ok) {
                        throw new Error(await parseApiErrorResponse(response));
                    }
                    const responseData = await response.text();
                    const targetElement = document.getElementById("mainplot");
                    if (targetElement) {
                        targetElement.outerHTML = responseData;
                        const updatedStep = document.querySelector(
                            `#mainplot .plot-step[data-step-index="${stepIdx}"]`
                        );
                        focusEditedTarget(updatedStep || document.getElementById("mainplot"), {
                            block: "start"
                        });
                    }
                })
                .catch(function (err) {
                    console.error("Error removing plot media:", err);
                    removeBtn.disabled = false;
                    window.alert(`Unable to remove item: ${err.message}`);
                });
        }
    });

    plotMediaKindTabs.forEach(function (tab) {
        tab.addEventListener("click", function () {
            if (!isSubmittingPlotMedia) {
                setPlotMediaKind(tab.getAttribute("data-plot-media-kind"));
            }
        });
    });

    plotMediaModeTabs.forEach(function (tab) {
        tab.addEventListener("click", function () {
            if (!isSubmittingPlotMedia) {
                setPlotMediaMode(tab.getAttribute("data-plot-media-mode"));
            }
        });
    });

    closePlotMediaModalBtn.addEventListener("click", function () { closePlotMediaModal(false); });
    cancelPlotMediaBtn.addEventListener("click", function () { closePlotMediaModal(false); });

    window.addEventListener("click", function (event) {
        if (event.target === plotMediaModal) {
            closePlotMediaModal(false);
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && plotMediaModal.style.display === "block") {
            closePlotMediaModal(false);
        }
    });

    plotMediaForm.addEventListener("submit", async function (event) {
        event.preventDefault();

        const stepIndex = Number.parseInt(plotMediaStepIndex.value, 10);
        const kind = plotMediaKind.value === "image" ? "image" : "map";
        const mode = plotMediaMode.value === "url" ? "url" : "ai";
        const payload = {
            stepIndex: stepIndex,
            kind: kind,
            mode: mode,
            title: plotMediaTitleInput.value.trim(),
            description: plotMediaDescriptionInput.value.trim()
        };

        if (mode === "ai") {
            const promptText = plotMediaPromptInput.value.trim();
            if (!promptText) {
                showPlotMediaError("Please describe the map or image to generate.");
                plotMediaPromptInput.focus();
                return;
            }
            payload.prompt = promptText;
        } else {
            const urlText = plotMediaUrlInput.value.trim();
            if (!urlText) {
                showPlotMediaError("Please enter an image or map URL.");
                plotMediaUrlInput.focus();
                return;
            }
            payload.url = urlText;
        }

        clearPlotMediaError();
        setPlotMediaSubmittingState(true);

        try {
            const response = await fetch("/api/mainplot/media", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "Accept": "text/html"
                },
                body: JSON.stringify(payload)
            });

            if (!response.ok) {
                throw new Error(await parseApiErrorResponse(response));
            }

            const responseData = await response.text();
            const targetElement = document.getElementById("mainplot");
            if (!targetElement) {
                throw new Error("Could not find section 'mainplot' on page.");
            }

            targetElement.outerHTML = responseData;
            setPlotMediaSubmittingState(false);
            closePlotMediaModal(true);
            const updatedStep = document.querySelector(
                `#mainplot .plot-step[data-step-index="${stepIndex}"]`
            );
            focusEditedTarget(updatedStep || document.getElementById("mainplot"), {
                block: "start"
            });
        } catch (error) {
            console.error("Error adding plot step map/image:", error);
            showPlotMediaError(`Unable to add map/image: ${error.message}`);
        } finally {
            if (isSubmittingPlotMedia) {
                setPlotMediaSubmittingState(false);
            }
        }
    });
}

// Individual Player Character Sheet Editor (Manual + AI)
const characterEditModal = document.getElementById("characterEditModal");
const characterEditForm = document.getElementById("characterEditForm");
const characterEditIndex = document.getElementById("characterEditIndex");
const characterEditMode = document.getElementById("characterEditMode");
const characterEditModalTitle = document.getElementById("characterEditModalTitle");
const manualCharacterEditFields = document.getElementById("manualCharacterEditFields");
const manualCharacterFieldsContainer = document.getElementById("manualCharacterFieldsContainer");
const manualCharacterRegenerateImage = document.getElementById("manualCharacterRegenerateImage");
const aiCharacterEditFields = document.getElementById("aiCharacterEditFields");
const characterEditPrompt = document.getElementById("characterEditPrompt");
const closeCharacterEditModalBtn = document.getElementById("closeCharacterEditModal");
const cancelCharacterEditBtn = document.getElementById("cancelCharacterEdit");
const submitCharacterEditBtn = document.getElementById("submitCharacterEdit");
const characterEditError = document.getElementById("characterEditError");
const characterEditStatus = document.getElementById("characterEditStatus");
const characterEditModeTabs = characterEditModal
    ? characterEditModal.querySelectorAll(".character-edit-mode-tab")
    : [];

let isSubmittingCharacterEdit = false;
let characterDraftData = null;
let loadedCharacterIndex = null;

function showCharacterEditError(message) {
    characterEditError.textContent = message;
    characterEditError.style.display = "block";
}

function clearCharacterEditError() {
    characterEditError.textContent = "";
    characterEditError.style.display = "none";
}

function setCharacterEditSubmittingState(submitting, statusText) {
    isSubmittingCharacterEdit = submitting;
    submitCharacterEditBtn.disabled = submitting;
    cancelCharacterEditBtn.disabled = submitting;
    closeCharacterEditModalBtn.disabled = submitting;
    characterEditModeTabs.forEach(function (tab) {
        tab.disabled = submitting;
    });
    if (statusText) {
        characterEditStatus.textContent = statusText;
    }
    characterEditStatus.style.display = submitting ? "block" : "none";
}

function renderSingleCharacterManualForm() {
    manualCharacterFieldsContainer.textContent = "";
    if (!characterDraftData) {
        return;
    }
    renderSinglePlayerCharacterFields(
        manualCharacterFieldsContainer,
        characterDraftData,
        renderSingleCharacterManualForm
    );
}

async function loadSingleCharacterData(charIdx) {
    clearCharacterEditError();
    manualCharacterFieldsContainer.textContent = "Loading character sheet...";
    setCharacterEditSubmittingState(true, "Loading character data...");

    try {
        const response = await fetch(`/api/campaign/player-characters/${encodeURIComponent(charIdx)}`, {
            headers: { Accept: "application/json" }
        });
        if (!response.ok) {
            throw new Error(await parseApiErrorResponse(response));
        }
        const payload = await response.json();
        characterDraftData = payload.character || null;
        loadedCharacterIndex = charIdx;
        renderSingleCharacterManualForm();
    } catch (error) {
        console.error("Error loading character sheet:", error);
        manualCharacterFieldsContainer.textContent = "";
        showCharacterEditError(`Unable to load character sheet: ${error.message}`);
    } finally {
        setCharacterEditSubmittingState(false);
    }
}

function setCharacterEditMode(mode) {
    const normalized = mode === "ai" ? "ai" : "manual";
    characterEditMode.value = normalized;
    characterEditModeTabs.forEach(function (tab) {
        const active = tab.getAttribute("data-character-edit-mode") === normalized;
        tab.classList.toggle("active", active);
        tab.setAttribute("aria-selected", active ? "true" : "false");
    });

    if (normalized === "ai") {
        manualCharacterEditFields.style.display = "none";
        aiCharacterEditFields.style.display = "block";
        submitCharacterEditBtn.textContent = "Update with AI";
        characterEditStatus.textContent = "Updating character with AI...";
        characterEditPrompt.focus();
    } else {
        manualCharacterEditFields.style.display = "block";
        aiCharacterEditFields.style.display = "none";
        submitCharacterEditBtn.textContent = "Save Character";
        characterEditStatus.textContent = "Saving character...";
        const idx = Number.parseInt(characterEditIndex.value, 10);
        if (!Number.isNaN(idx) && (loadedCharacterIndex !== idx || !characterDraftData)) {
            loadSingleCharacterData(idx);
        }
    }
    clearCharacterEditError();
}

function openCharacterEditModal(charIdx, charName) {
    characterEditIndex.value = String(charIdx);
    characterEditModalTitle.textContent = charName
        ? `Edit Character: ${charName}`
        : `Edit Character #${charIdx + 1}`;
    characterEditPrompt.value = "";
    manualCharacterRegenerateImage.checked = false;
    characterDraftData = null;
    loadedCharacterIndex = null;
    manualCharacterFieldsContainer.textContent = "";
    clearCharacterEditError();
    setCharacterEditSubmittingState(false);
    characterEditModal.style.display = "block";
    characterEditModal.setAttribute("aria-hidden", "false");
    setCharacterEditMode("ai");
}

function closeCharacterEditModal(skipRestoreFocus) {
    if (isSubmittingCharacterEdit) {
        return;
    }
    characterEditModal.style.display = "none";
    characterEditModal.setAttribute("aria-hidden", "true");
    clearCharacterEditError();
    if (!skipRestoreFocus) {
        restoreLastModalTrigger();
    } else {
        lastModalTrigger = null;
    }
}

if (characterEditModal && characterEditForm) {
    document.addEventListener("click", function (event) {
        const editCharBtn = event.target.closest(".edit-character-btn");
        if (!editCharBtn) {
            return;
        }
        const parsedIdx = Number.parseInt(editCharBtn.getAttribute("data-character-index"), 10);
        if (Number.isNaN(parsedIdx)) {
            return;
        }
        const sheetEl = editCharBtn.closest(".character-sheet");
        const nameEl = sheetEl ? sheetEl.querySelector(".pc-name") : null;
        const charName =
            (nameEl && nameEl.textContent.trim()) ||
            editCharBtn.getAttribute("data-character-name") ||
            "";
        lastModalTrigger = editCharBtn;
        openCharacterEditModal(parsedIdx, charName);
    });

    characterEditModeTabs.forEach(function (tab) {
        tab.addEventListener("click", function () {
            if (!isSubmittingCharacterEdit) {
                setCharacterEditMode(tab.getAttribute("data-character-edit-mode"));
            }
        });
    });

    closeCharacterEditModalBtn.addEventListener("click", function () { closeCharacterEditModal(false); });
    cancelCharacterEditBtn.addEventListener("click", function () { closeCharacterEditModal(false); });

    window.addEventListener("click", function (event) {
        if (event.target === characterEditModal) {
            closeCharacterEditModal(false);
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && characterEditModal.style.display === "block") {
            closeCharacterEditModal(false);
        }
    });

    characterEditForm.addEventListener("submit", async function (event) {
        event.preventDefault();

        const charIdx = Number.parseInt(characterEditIndex.value, 10);
        const mode = characterEditMode.value === "ai" ? "ai" : "manual";
        const payload = { mode: mode };

        if (mode === "manual") {
            if (!characterDraftData) {
                showCharacterEditError("Character sheet has not finished loading yet.");
                return;
            }
            payload.character = characterDraftData;
            payload.regenerateImage = Boolean(manualCharacterRegenerateImage.checked);
        } else {
            const promptText = characterEditPrompt.value.trim();
            if (!promptText) {
                showCharacterEditError("Please describe how you want to update this character.");
                characterEditPrompt.focus();
                return;
            }
            payload.prompt = promptText;
        }

        clearCharacterEditError();
        setCharacterEditSubmittingState(
            true,
            mode === "ai"
                ? "Updating character with AI..."
                : payload.regenerateImage
                    ? "Saving character and regenerating portrait..."
                    : "Saving character..."
        );

        try {
            const response = await fetch(
                `/api/campaign/player-characters/${encodeURIComponent(charIdx)}/edit`,
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "Accept": "text/html"
                    },
                    body: JSON.stringify(payload)
                }
            );

            if (!response.ok) {
                throw new Error(await parseApiErrorResponse(response));
            }

            const responseData = await response.text();
            const targetElement = document.getElementById("player_characters");
            if (!targetElement) {
                throw new Error("Could not find section 'player_characters' on page.");
            }

            targetElement.outerHTML = responseData;
            setCharacterEditSubmittingState(false);
            closeCharacterEditModal(true);
            const sheets = document.querySelectorAll("#player_characters .character-sheet");
            const updatedSheet = sheets[charIdx] || document.getElementById("player_characters");
            focusEditedTarget(updatedSheet, { block: "start" });
        } catch (error) {
            console.error("Error updating individual character sheet:", error);
            showCharacterEditError(`Unable to update character: ${error.message}`);
        } finally {
            if (isSubmittingCharacterEdit) {
                setCharacterEditSubmittingState(false);
            }
        }
    });
}
