import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { FileBlob, PresentationFile } from "@oai/artifact-tool";

const workspaceDir = "/Users/mikieteriri/proj/AUTDtest/FrictionAUTD";
const buildDir = path.join(workspaceDir, ".ppt-build", "1113a_v2");
const sourcePath = path.join(workspaceDir, "ppt", "XUCAIXIAO_0911a.pptx");
const finalPath = path.join(workspaceDir, "ppt", "XUCAIXIAO_1113a_v2.pptx");
const skillDir = "/Users/mikieteriri/.codex/plugins/cache/openai-primary-runtime/presentations/26.1111.10930/skills/presentations";
const runtimePython = "/Users/mikieteriri/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3";
const FONT = "Arial";
const BLACK = "#111111";
const GRAY = "#555555";
const RED = "#C43D3D";

function addText(slide, text, position, style = {}, name = undefined) {
  const shape = slide.shapes.add({
    geometry: "textbox",
    name,
    position,
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  shape.text = text;
  shape.text.style = {
    typeface: FONT,
    fontSize: 24,
    color: BLACK,
    verticalAlignment: "top",
    autoFit: "shrinkText",
    wrap: "square",
    insets: 0,
    ...style,
  };
  return shape;
}

function title(slide, text) {
  addText(slide, text, { left: 90, top: 68, width: 1100, height: 62 }, {
    fontSize: 43,
    bold: true,
    color: BLACK,
  }, "slide-title");
}

function notes(slide, text) {
  slide.speakerNotes.text = text;
  slide.speakerNotes.setVisible(true);
}

async function writeBlob(filePath, blob) {
  await fs.writeFile(filePath, new Uint8Array(await blob.arrayBuffer()));
}

async function main() {
  await fs.mkdir(buildDir, { recursive: true });
  const p = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
  p.slides.keep([0]);

  // Slide 1: copied directly from XUCAIXIAO_0911a.pptx.
  notes(p.slides.items[0], "Today I will report the feedback from the previous audio and tactile pilot experiment, the changes I plan to make, and the next pilot experiment. I will focus on the spatial relationship between sound and touch, the evaluation method, and the basic ultrasonic stroking sensation.");

  // Slide 2
  {
    const s = p.slides.add({ background: { fill: "#FFFFFF" } });
    title(s, "Feedback from the Previous Experiment");
    const items = [
      ["1.", "The perceived friction position did not always match the sound."],
      ["2.", "The audio source contained unwanted background noise."],
      ["3.", "Some questions and the rating method were difficult to understand."],
      ["4.", "The ultrasonic sensation differed from the stroking sensation that some participants imagined."],
    ];
    items.forEach(([n, text], i) => {
      const y = 164 + i * 104;
      addText(s, n, { left: 90, top: y, width: 48, height: 36 }, { fontSize: 28, bold: true });
      addText(s, text, { left: 150, top: y, width: 1010, height: 64 }, { fontSize: 26, color: BLACK });
    });
    addText(s, "This presentation focuses on the changes that can be prepared before the next pilot experiment.", { left: 90, top: 604, width: 1080, height: 48 }, { fontSize: 24, bold: true });
    notes(s, "The previous experiment produced four main comments. First, the friction position suggested by the sound did not always match the position felt on the arm. Second, the recording contained background noise. Third, some questions and the rating method were difficult to understand. Finally, several participants said that the ultrasonic sensation was different from the stroking sensation that they had imagined. In this presentation, I will explain the changes that I can prepare before the next pilot experiment. The dedicated audio-noise slide has been removed, because the new recording device should address both spatial recording and recording quality after it arrives.");
  }

  // Slide 3
  {
    const s = p.slides.add({ background: { fill: "#FFFFFF" } });
    title(s, "Improving Audio–Tactile Correspondence");
    addText(s, "Problem", { left: 90, top: 160, width: 220, height: 34 }, { fontSize: 28, bold: true });
    addText(s, "The sound and the perceived friction position did not always correspond.", { left: 90, top: 206, width: 980, height: 64 }, { fontSize: 26 });

    addText(s, "Planned solution", { left: 90, top: 310, width: 260, height: 34 }, { fontSize: 28, bold: true });
    addText(s, "Use a binaural microphone to record friction sounds with clearer left–right spatial information.", { left: 90, top: 356, width: 1030, height: 68 }, { fontSize: 26 });

    addText(s, "Current status", { left: 90, top: 464, width: 260, height: 34 }, { fontSize: 28, bold: true });
    addText(s, "The microphone has been ordered but has not arrived yet.", { left: 90, top: 510, width: 980, height: 46 }, { fontSize: 26, color: RED, bold: true });
    addText(s, "Further recording and correspondence testing cannot begin until the new device arrives.", { left: 90, top: 574, width: 1050, height: 54 }, { fontSize: 25, color: GRAY });
    notes(s, "The first problem was the mismatch between the sound position and the friction position felt on the arm. To address this, I ordered a binaural microphone. The new microphone should let me record friction sounds with clearer left and right spatial information. This may make it possible to move the perceived sound position together with the ultrasonic focal position. However, the microphone has not arrived yet. Therefore, I cannot record the new audio or test the spatial correspondence at this stage. After the device arrives, I will first check the recording quality and then test whether the sound position matches the tactile movement more naturally.");
  }

  // Slide 4
  {
    const s = p.slides.add({ background: { fill: "#FFFFFF" } });
    title(s, "Improving the Evaluation Method");
    addText(s, "Keep", { left: 90, top: 160, width: 150, height: 34 }, { fontSize: 28, bold: true });
    addText(s, "Pairwise comparison with two markers on a continuous scale", { left: 90, top: 206, width: 500, height: 72 }, { fontSize: 25 });
    addText(s, "Remove", { left: 90, top: 324, width: 150, height: 34 }, { fontSize: 28, bold: true });
    addText(s, "“Satisfying” because its meaning overlaps with Pleasantness", { left: 90, top: 370, width: 500, height: 72 }, { fontSize: 25 });
    addText(s, "Separate", { left: 90, top: 488, width: 150, height: 34 }, { fontSize: 28, bold: true });
    addText(s, "General comfort, temporal alignment, and similarity to real stroking", { left: 90, top: 534, width: 500, height: 76 }, { fontSize: 25 });

    addText(s, "Revised questions", { left: 660, top: 160, width: 300, height: 34 }, { fontSize: 28, bold: true });
    addText(s, "Pleasantness\nRelaxation\nNaturalness\nComfort\nTemporal alignment\nStroking similarity", { left: 660, top: 210, width: 450, height: 350 }, { fontSize: 27, lineSpacing: 1.3 });
    notes(s, "The evaluation method also needs to be simplified. I will keep the pairwise comparison method because participants can directly compare two experiences and show the size of the difference with two markers. I will remove satisfying because its Japanese meaning overlaps too much with pleasantness. I will also separate general comfort from two more specific perceptual factors. Temporal alignment will ask whether the sound and tactile sensations felt synchronized in time. Stroking similarity will ask whether the tactile sensation felt similar to real stroking. The revised questionnaire will therefore measure pleasantness, relaxation, naturalness, comfort, temporal alignment, and stroking similarity as separate items.");
  }

  // Slide 5
  {
    const s = p.slides.add({ background: { fill: "#FFFFFF" } });
    title(s, "Improving the Ultrasonic Stroking Sensation");
    addText(s, "Current parameters", { left: 90, top: 160, width: 360, height: 38 }, { fontSize: 29, bold: true });
    addText(s, "40 kHz carrier\n200 Hz position update\nIntensity 255\nNo additional amplitude modulation\nAverage movement speed: about 180 mm/s\nTravel range: 150 mm", { left: 90, top: 214, width: 500, height: 330 }, { fontSize: 25, lineSpacing: 1.25 });

    addText(s, "Planned changes", { left: 660, top: 160, width: 360, height: 38 }, { fontSize: 29, bold: true });
    addText(s, "Keep the carrier and update rate\nReduce movement speed toward 80 mm/s\nStart with a 40–60 mm travel range\nTest a focus 30 mm above the skin\nTest 10 Hz AM after speed and height\nAdjust intensity for a soft, clear sensation", { left: 660, top: 214, width: 520, height: 350 }, { fontSize: 25, lineSpacing: 1.25 });

    addText(s, "Change one parameter at a time.", { left: 90, top: 608, width: 620, height: 42 }, { fontSize: 27, bold: true });
    notes(s, "Some participants said that the ultrasonic sensation did not feel like real or imagined stroking. The current system uses a 40 kilohertz carrier, a 200 hertz position update, no additional amplitude modulation, maximum intensity, a speed of about 180 millimeters per second, and a 150 millimeter travel range. I will keep the carrier and update rate. I will first reduce the speed toward about 80 millimeters per second and shorten the range to 40 to 60 millimeters. Then I will test a focus about 30 millimeters above the skin. After speed and height are optimized, I will test 10 hertz amplitude modulation and adjust intensity. I will change only one parameter at a time.");
  }

  // Slide 6
  {
    const s = p.slides.add({ background: { fill: "#FFFFFF" } });
    title(s, "Step-by-Step Optimization");
    const tests = [
      ["Test 1 — Movement speed", "60, 80, and 100 mm/s   First candidate: 80 mm/s"],
      ["Test 2 — Focus height", "0, 15, 30, and 50 mm above the skin   First candidate: 30 mm"],
      ["Test 3 — Amplitude modulation", "No AM, 10 Hz, and 25 Hz   First candidate: 10 Hz"],
      ["Test 4 — Intensity", "Adjust individually for a soft but clearly detectable sensation"],
    ];
    tests.forEach(([head, body], i) => {
      const y = 158 + i * 106;
      addText(s, head, { left: 90, top: y, width: 460, height: 38 }, { fontSize: 27, bold: true });
      addText(s, body, { left: 570, top: y, width: 610, height: 62 }, { fontSize: 24, color: GRAY });
    });
    addText(s, "Evaluation criteria", { left: 90, top: 590, width: 280, height: 34 }, { fontSize: 27, bold: true });
    addText(s, "Stroking similarity, pleasantness, smoothness, softness, continuity, airflow sensation, and cold sensation", { left: 370, top: 590, width: 810, height: 62 }, { fontSize: 23 });
    notes(s, "I will optimize the stimulation in four steps. First, I will compare movement speeds of 60, 80, and 100 millimeters per second. The first candidate is 80. Second, after choosing the speed, I will compare focus heights of zero, 15, 30, and 50 millimeters above the skin. The first candidate is 30 millimeters. Third, I will compare no amplitude modulation, 10 hertz, and 25 hertz. Finally, I will adjust intensity individually. I will use the same evaluation criteria for each test, including similarity to real stroking, pleasantness, smoothness, softness, continuity, airflow sensation, and cold sensation.");
  }

  // Slide 7
  {
    const s = p.slides.add({ background: { fill: "#FFFFFF" } });
    title(s, "Updated Audio-to-Tactile Generation");
    addText(s, "Old approach", { left: 90, top: 160, width: 230, height: 36 }, { fontSize: 28, bold: true });
    addText(s, "Audio features strongly determined the focal trajectory and could create unnatural changes in speed and movement.", { left: 90, top: 210, width: 1040, height: 70 }, { fontSize: 25, color: GRAY });

    addText(s, "New approach", { left: 90, top: 318, width: 230, height: 36 }, { fontSize: 28, bold: true });
    addText(s, "Spectral flux: friction-event timing\nRMS / audio envelope: moderate intensity changes\nStroke generator: speed, range, focus height, and trajectory\nAUTD: smooth stroking-like stimulation", { left: 90, top: 370, width: 1010, height: 190 }, { fontSize: 25, lineSpacing: 1.25 });

    addText(s, "Audio determines WHEN the tactile event happens. The stroking model determines HOW the focus moves.", { left: 90, top: 590, width: 1080, height: 64 }, { fontSize: 27, bold: true });
    notes(s, "The updated system will separate event timing from focal movement. In the old approach, audio features strongly affected the trajectory, which could create unnatural changes in speed and position. In the new approach, spectral flux will determine when a friction event occurs. RMS or the audio envelope will control only moderate intensity changes. A separate stroke generator will control movement speed, range, focus height, and trajectory. The AUTD will then reproduce a smoother stroking sensation. The main idea is that audio determines when the tactile event happens, while the stroking model determines how the focal point moves.");
  }

  // Slide 8
  {
    const s = p.slides.add({ background: { fill: "#FFFFFF" } });
    title(s, "Next Step");
    addText(s, "1.", { left: 90, top: 220, width: 48, height: 42 }, { fontSize: 30, bold: true });
    addText(s, "Record new friction sounds with the binaural microphone after it arrives.", { left: 150, top: 220, width: 980, height: 72 }, { fontSize: 29, bold: true });
    addText(s, "2.", { left: 90, top: 368, width: 48, height: 42 }, { fontSize: 30, bold: true });
    addText(s, "Repeat the pilot experiment using the new recordings and the improved tactile stimulus.", { left: 150, top: 368, width: 980, height: 90 }, { fontSize: 29, bold: true });
    addText(s, "Further testing will begin after the new recording device arrives.", { left: 150, top: 528, width: 950, height: 56 }, { fontSize: 25, color: GRAY });
    notes(s, "The next step depends on the arrival of the new binaural microphone. After it arrives, I will record new friction sounds with clearer spatial information and check the recording quality. I will then update the audio and tactile mapping if necessary and repeat the pilot experiment using the new recordings and the improved ultrasonic stroking stimulus. Until the device arrives, I cannot perform the spatial recording test, so I will use the remaining time to prepare the questionnaire and the parameter optimization procedure.");
  }

  for (const [index, slide] of p.slides.items.entries()) {
    const stem = `slide-${String(index + 1).padStart(2, "0")}`;
    await writeBlob(path.join(buildDir, `${stem}.png`), await p.export({ slide, format: "png", scale: 1 }));
  }
  await writeBlob(path.join(buildDir, "montage.webp"), await p.export({ format: "webp", montage: true }));

  const { finalizePresentation } = await import(pathToFileURL(path.join(skillDir, "container_tools", "artifact_tool_utils.mjs")).href);
  const stagingDir = path.join(buildDir, "finalizer");
  await fs.mkdir(stagingDir, { recursive: true });
  const candidatePath = path.join(stagingDir, "candidate.pptx");
  await (await PresentationFile.exportPptx(p)).save(candidatePath);
  const result = await finalizePresentation({
    explicitTotalSlideCount: 8,
    requiredNativeTableOwnerSlides: [],
    requiredNativeChartOwnerSlides: [],
    workspaceDir,
    candidatePath,
    finalPath,
    pythonExecutable: runtimePython,
    integrityValidatorPath: path.join(skillDir, "container_tools", "inspect_presentation_package_integrity.py"),
    layoutValidatorPath: path.join(skillDir, "container_tools", "inspect_presentation_layout_geometry.py"),
    layoutArgs: [
      "--expected-slide-size-emu", "12192000,6858000",
      "--validate-heading-fit",
    ],
    fontPolicy: { basis: "design", families: [FONT, "等线 Light"] },
    verifyArtifactToolImport: true,
    receiptPath: path.join(stagingDir, "XUCAIXIAO_1113a_v2.validation.json"),
  });
  console.log(JSON.stringify({ finalPath, result }, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
