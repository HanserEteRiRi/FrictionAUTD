import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { Presentation, PresentationFile } from "@oai/artifact-tool";

const workspaceDir = "/Users/mikieteriri/proj/AUTDtest/FrictionAUTD";
const buildDir = path.join(workspaceDir, ".ppt-build", "1113a");
const finalPath = path.join(workspaceDir, "ppt", "XUCAIXIAO_1113a.pptx");
const skillDir = "/Users/mikieteriri/.codex/plugins/cache/openai-primary-runtime/presentations/26.1111.10930/skills/presentations";
const runtimePython = "/Users/mikieteriri/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3";

const FONT = "Arial";
const C = {
  ink: "#17212B",
  muted: "#5B6773",
  line: "#D8DEE5",
  pale: "#F4F7F9",
  blue: "#176B87",
  blueSoft: "#E8F3F7",
  orange: "#D97706",
  orangeSoft: "#FFF3E5",
  red: "#C94444",
  redSoft: "#FBECEC",
  green: "#2E7D68",
  white: "#FFFFFF",
};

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
    color: C.ink,
    verticalAlignment: "top",
    autoFit: "shrinkText",
    wrap: "square",
    insets: 0,
    ...style,
  };
  return shape;
}

function addRect(slide, position, fill, name = undefined, lineFill = "none", lineWidth = 0) {
  return slide.shapes.add({
    geometry: "rect",
    name,
    position,
    fill,
    line: { style: "solid", fill: lineFill, width: lineWidth },
  });
}

function addHeader(slide, title, section) {
  addText(slide, section.toUpperCase(), { left: 64, top: 32, width: 520, height: 20 }, {
    fontSize: 14,
    bold: true,
    color: C.blue,
    letterSpacing: 1,
  }, "section-label");
  addText(slide, title, { left: 64, top: 55, width: 1120, height: 54 }, {
    fontSize: 40,
    bold: true,
    color: C.ink,
  }, "slide-title");
  addRect(slide, { left: 64, top: 110, width: 1152, height: 2 }, C.line, "title-rule");
}

function addFooter(slide, page) {
  addRect(slide, { left: 64, top: 681, width: 1152, height: 1 }, C.line, "footer-rule");
  addText(slide, "FrictionAUTD · Weekly Meeting · 13 Nov 2026", { left: 64, top: 690, width: 500, height: 18 }, {
    fontSize: 12,
    color: "#7A8692",
  }, "footer-left");
  addText(slide, String(page), { left: 1160, top: 690, width: 56, height: 18 }, {
    fontSize: 12,
    color: "#7A8692",
    alignment: "right",
  }, "footer-page");
}

function addBandRow(slide, y, number, heading, detail, accent = C.red) {
  addText(slide, String(number).padStart(2, "0"), { left: 72, top: y, width: 64, height: 42 }, {
    fontSize: 28,
    bold: true,
    color: accent,
  });
  addText(slide, heading, { left: 154, top: y, width: 330, height: 34 }, {
    fontSize: 24,
    bold: true,
  });
  addText(slide, detail, { left: 492, top: y + 1, width: 700, height: 52 }, {
    fontSize: 22,
    color: C.muted,
  });
  addRect(slide, { left: 154, top: y + 62, width: 1038, height: 1 }, C.line);
}

function addGoal(slide, text) {
  addRect(slide, { left: 64, top: 598, width: 6, height: 52 }, C.blue);
  addText(slide, "GOAL", { left: 88, top: 598, width: 88, height: 20 }, {
    fontSize: 14,
    bold: true,
    color: C.blue,
  });
  addText(slide, text, { left: 88, top: 620, width: 1090, height: 32 }, {
    fontSize: 22,
    bold: true,
  });
}

function setNotes(slide, text) {
  slide.speakerNotes.text = text;
  slide.speakerNotes.setVisible(true);
}

async function writeBlob(filePath, blob) {
  await fs.writeFile(filePath, new Uint8Array(await blob.arrayBuffer()));
}

async function main() {
  await fs.mkdir(buildDir, { recursive: true });
  const p = Presentation.create({ slideSize: { width: 1280, height: 720 } });

  // Slide 1
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Feedback from the Previous Experiment", "Experiment revision");
    addText(s, "Four issues to address before the next experiment", { left: 64, top: 132, width: 850, height: 30 }, {
      fontSize: 22,
      color: C.muted,
    });
    addBandRow(s, 188, 1, "Spatial mismatch", "The sound and the perceived friction position did not always correspond.");
    addBandRow(s, 286, 2, "Noisy audio", "The friction recordings contained unwanted background noise.");
    addBandRow(s, 384, 3, "Unclear evaluation", "Some questions and the rating method were difficult or ambiguous.");
    addBandRow(s, 482, 4, "Unnatural stroking", "The ultrasonic sensation differed from the stroking that some participants imagined.");
    addText(s, "The following slides describe how each issue will be addressed.", { left: 64, top: 604, width: 1120, height: 34 }, {
      fontSize: 23,
      bold: true,
      color: C.blue,
    });
    addFooter(s, 1);
    setNotes(s, "In the previous experiment, participants pointed out four main problems. First, the position suggested by the sound did not always match the friction position that they felt on the arm. Second, the audio contained background noise. This may have affected both perception and the spectral flux analysis. Third, some parts of the questionnaire and the rating method were difficult to understand. Finally, several participants said that the ultrasonic stimulation did not feel like the stroking sensation that they had imagined. Today, I will explain how I plan to address these four issues before repeating the full audio and tactile experiment.");
  }

  // Slide 2
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Improving Audio–Tactile Correspondence", "Feedback 1");
    addRect(s, { left: 64, top: 144, width: 420, height: 152 }, C.redSoft);
    addText(s, "PROBLEM", { left: 88, top: 166, width: 120, height: 22 }, { fontSize: 15, bold: true, color: C.red });
    addText(s, "The sound suggested a different location or movement from the tactile focus on the arm.", { left: 88, top: 204, width: 360, height: 70 }, { fontSize: 25, bold: true });

    addText(s, "Design response", { left: 540, top: 144, width: 300, height: 30 }, { fontSize: 25, bold: true, color: C.blue });
    const responses = [
      ["1", "Reconsider how audio information maps to tactile motion."],
      ["2", "Use audio mainly for event timing and moderate intensity changes."],
      ["3", "Let a stroking model generate a smooth and physically plausible trajectory."],
      ["4", "Later test spatialized audio or stereo panning that follows the focus."],
    ];
    responses.forEach(([n, text], i) => {
      const y = 194 + i * 86;
      addText(s, n, { left: 540, top: y, width: 42, height: 38 }, { fontSize: 26, bold: true, color: C.orange });
      addText(s, text, { left: 594, top: y, width: 596, height: 58 }, { fontSize: 22, color: C.ink });
      if (i < 3) addRect(s, { left: 594, top: y + 68, width: 596, height: 1 }, C.line);
    });
    addGoal(s, "Make the auditory and tactile events feel like the same interaction.");
    addFooter(s, 2);
    setNotes(s, "The first issue concerns audio and tactile correspondence. Some participants felt that the sound came from a different place, or suggested a different movement, from the stimulation on the arm. I should not assume that a friction sound contains reliable position information. Instead, the sound can control when a friction event occurs and how strong it should feel. A separate stroking model can control the focal path, speed, range, and height. This should prevent small audio changes from creating unnatural motion. If a position mismatch still remains, I can later test stereo panning or spatialized audio that follows the focal position. The goal is for the sound and touch to feel like one physical interaction.");
  }

  // Slide 3
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Improving the Friction Sound", "Feedback 2");
    addText(s, "Background noise can change perception and create false spectral-flux events.", { left: 64, top: 142, width: 1100, height: 36 }, {
      fontSize: 25,
      bold: true,
      color: C.red,
    });
    const stages = [
      ["01", "Record", "Use a quieter environment"],
      ["02", "Clean", "Remove noise and unrelated transients"],
      ["03", "Normalize", "Match sound levels across samples"],
      ["04", "Verify", "Check spectral flux after cleaning"],
      ["05", "Select", "Keep reproducible samples only"],
    ];
    stages.forEach(([num, head, detail], i) => {
      const x = 64 + i * 228;
      addText(s, num, { left: x, top: 236, width: 58, height: 30 }, { fontSize: 19, bold: true, color: C.orange });
      addText(s, head, { left: x, top: 274, width: 190, height: 34 }, { fontSize: 26, bold: true });
      addText(s, detail, { left: x, top: 320, width: 190, height: 86 }, { fontSize: 20, color: C.muted });
      if (i < 4) addRect(s, { left: x + 190, top: 288, width: 28, height: 2 }, C.line);
    });
    addRect(s, { left: 64, top: 460, width: 1152, height: 84 }, C.blueSoft);
    addText(s, "Validation check", { left: 88, top: 482, width: 220, height: 28 }, { fontSize: 22, bold: true, color: C.blue });
    addText(s, "Noise reduction should remove false peaks without erasing real friction events.", { left: 310, top: 482, width: 850, height: 32 }, { fontSize: 22, bold: true });
    addGoal(s, "Create a stable audio input for reliable audio-to-tactile conversion.");
    addFooter(s, 3);
    setNotes(s, "The second issue is the audio source. The recordings contained noise and unnecessary transient sounds. This is a perceptual problem, but it also affects the analysis because spectral flux responds to rapid spectral changes. A noise event can therefore become a false friction trigger. For the next experiment, I will record cleaner friction sounds in a quieter environment, remove background noise, and normalize the level across recordings. After cleaning, I will inspect the spectral flux again and confirm that the algorithm still detects the real friction events. I will use only samples that can be reproduced under the same conditions. The goal is to create a stable audio input and a more reliable tactile signal.");
  }

  // Slide 4
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Improving the Evaluation Method", "Feedback 3");
    addText(s, "Keep", { left: 64, top: 146, width: 100, height: 28 }, { fontSize: 20, bold: true, color: C.green });
    addText(s, "Pairwise comparison with two markers on a continuous scale", { left: 64, top: 184, width: 470, height: 68 }, { fontSize: 25, bold: true });
    addText(s, "Avoid", { left: 64, top: 284, width: 100, height: 28 }, { fontSize: 20, bold: true, color: C.red });
    addText(s, "Adding “Satisfying” as another general emotional item because it overlaps with Pleasantness", { left: 64, top: 322, width: 470, height: 92 }, { fontSize: 23, bold: true });
    addText(s, "Separate emotional quality from correspondence and realism", { left: 64, top: 464, width: 470, height: 62 }, { fontSize: 25, bold: true, color: C.blue });

    addText(s, "Revised question set", { left: 608, top: 146, width: 360, height: 32 }, { fontSize: 25, bold: true, color: C.blue });
    const qs = [
      ["Emotional quality", "Pleasantness · Relaxation · Naturalness · Comfort"],
      ["Temporal alignment", "How well did the sound and tactile sensations feel aligned in time?"],
      ["Stroking similarity", "How similar did the tactile sensation feel to a real stroking sensation?"],
    ];
    qs.forEach(([label, text], i) => {
      const y = 202 + i * 128;
      addText(s, label, { left: 608, top: y, width: 250, height: 26 }, { fontSize: 18, bold: true, color: i === 0 ? C.orange : C.blue });
      addText(s, text, { left: 608, top: y + 36, width: 570, height: 76 }, { fontSize: 22, color: C.ink });
      if (i < 2) addRect(s, { left: 608, top: y + 112, width: 570, height: 1 }, C.line);
    });
    addGoal(s, "Measure emotion, temporal matching, and stroking realism as separate factors.");
    addFooter(s, 4);
    setNotes(s, "The third issue is the evaluation method. Some questions were difficult to distinguish, and Japanese words such as pleasant and satisfying can sound very similar. I will keep the pairwise comparison method, where participants place two markers on a continuous scale. However, I will not add satisfying as another general emotional measure because it overlaps with pleasantness. I will also separate comfort from temporal correspondence. The revised questionnaire will keep pleasantness, relaxation, naturalness, and comfort, and it will add two more specific questions. One asks how well the sound and touch felt aligned in time. The other asks how similar the tactile sensation felt to real stroking. This separates emotional quality, synchronization, and tactile realism.");
  }

  // Slide 5
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Improving the Ultrasonic Stroking Sensation", "Feedback 4");
    addText(s, "Keep the carrier and update rate. Change the motion and sensation parameters in stages.", { left: 64, top: 136, width: 1110, height: 34 }, {
      fontSize: 23,
      color: C.muted,
    });
    const values = [
      ["Parameter", "Current", "Planned change"],
      ["Carrier", "40 kHz", "Keep 40 kHz"],
      ["Position update", "200 Hz (5 ms)", "Keep 200 Hz"],
      ["Movement speed", "About 180 mm/s", "Start near 80 mm/s"],
      ["Travel range", "150 mm", "Begin with 40–60 mm"],
      ["Focus height", "Directly on the skin", "Test 30 mm above the skin first"],
      ["Amplitude modulation", "None", "Test 10 Hz after speed and height"],
      ["Intensity", "255", "Tune for soft, clearly detectable touch"],
    ];
    const table = s.tables.add({
      rows: values.length,
      columns: 3,
      left: 64,
      top: 190,
      width: 1152,
      height: 398,
      columnWidths: [250, 320, 582],
      values,
    });
    table.borders.assign({ style: "solid", fill: C.line, width: 1 });
    for (let r = 0; r < values.length; r++) {
      table.rows[r].height = r === 0 ? 48 : 50;
      for (let c = 0; c < 3; c++) {
        const cell = table.getCell(r, c);
        cell.fill = r === 0 ? C.blue : (r % 2 === 0 ? C.pale : C.white);
        cell.text.style = {
          typeface: FONT,
          fontSize: r === 0 ? 19 : 18,
          bold: r === 0 || c === 0,
          color: r === 0 ? C.white : C.ink,
          verticalAlignment: "middle",
          autoFit: "shrinkText",
          insets: { left: 12, right: 10, top: 5, bottom: 5 },
        };
      }
    }
    addRect(s, { left: 64, top: 610, width: 1152, height: 44 }, C.orangeSoft);
    addText(s, "Important: change one parameter at a time.", { left: 86, top: 620, width: 1080, height: 26 }, { fontSize: 22, bold: true, color: C.orange });
    addFooter(s, 5);
    setNotes(s, "The fourth issue is the stroking sensation itself. The current system uses a 40 kilohertz carrier, a 200 hertz position update, a movement speed of about 180 millimeters per second, a 150 millimeter travel range, no additional amplitude modulation, and maximum intensity. I will keep the carrier and position update because they already work reliably. The first major change will be the movement speed. I will reduce it toward about 80 millimeters per second and shorten the range to roughly 40 to 60 millimeters if necessary. I will also test a focus about 30 millimeters above the skin. After optimizing speed and height, I will test 10 hertz amplitude modulation and then adjust intensity for each participant. I will change one parameter at a time.");
  }

  // Slide 6
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Step-by-Step Optimization", "Parameter plan");
    const tests = [
      ["01", "Movement speed", "60 · 80 · 100 mm/s", "First candidate: 80 mm/s", "Current: about 180 mm/s"],
      ["02", "Focus height", "0 · 15 · 30 · 50 mm", "First candidate: 30 mm", "Test after choosing the speed"],
      ["03", "Amplitude modulation", "No AM · 10 Hz · 25 Hz", "First candidate: 10 Hz", "Test after speed and height"],
      ["04", "Intensity", "Adjust individually", "Soft and clearly perceptible", "Tune last"],
    ];
    tests.forEach(([num, title, values, candidate, note], i) => {
      const y = 154 + i * 106;
      addText(s, num, { left: 64, top: y, width: 52, height: 36 }, { fontSize: 27, bold: true, color: C.red });
      addText(s, title, { left: 134, top: y, width: 280, height: 32 }, { fontSize: 24, bold: true });
      addText(s, values, { left: 430, top: y, width: 320, height: 32 }, { fontSize: 23, bold: true, color: C.blue });
      addText(s, candidate, { left: 774, top: y, width: 310, height: 32 }, { fontSize: 22, bold: true, color: C.orange });
      addText(s, note, { left: 1090, top: y + 1, width: 126, height: 52 }, { fontSize: 16, color: C.muted, alignment: "right" });
      addRect(s, { left: 134, top: y + 72, width: 1082, height: 1 }, C.line);
    });
    addText(s, "Evaluate every test with the same criteria", { left: 64, top: 586, width: 430, height: 28 }, { fontSize: 21, bold: true, color: C.blue });
    addText(s, "Stroking similarity · Pleasantness · Smoothness · Softness · Continuity · Airflow · Cold sensation", { left: 64, top: 624, width: 1152, height: 32 }, { fontSize: 20, color: C.ink });
    addFooter(s, 6);
    setNotes(s, "I will optimize the parameters in four tests. First, I will compare movement speeds of about 60, 80, and 100 millimeters per second. The current speed is about 180, and my first candidate is 80. After choosing the speed, I will compare focus heights of zero, 15, 30, and 50 millimeters above the skin. My first candidate is 30 millimeters. Third, I will compare no amplitude modulation, 10 hertz, and 25 hertz. I will start with 10 hertz. Finally, I will adjust intensity individually to find a level that is easy to feel but still soft and comfortable. I will use the same evaluation criteria for every test so that the effects remain comparable.");
  }

  // Slide 7
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Updated Audio-to-Tactile Generation", "System concept");
    addText(s, "Old approach", { left: 64, top: 142, width: 160, height: 26 }, { fontSize: 18, bold: true, color: C.red });
    addText(s, "Audio features strongly controlled the focal trajectory, which could create unnatural changes in speed and motion.", { left: 226, top: 142, width: 950, height: 54 }, { fontSize: 23, color: C.muted });

    const nodes = [
      [64, 228, 220, 104, C.orangeSoft, C.orange, "Spectral flux", "Friction-event timing"],
      [64, 354, 220, 104, C.blueSoft, C.blue, "RMS / envelope", "Moderate intensity changes"],
      [394, 286, 320, 118, C.pale, C.ink, "Stroke generator", "Speed · range · height · trajectory"],
      [824, 286, 330, 118, "#EAF5F0", C.green, "AUTD output", "Smooth stroking-like stimulation"],
    ];
    nodes.forEach(([x, y, w, h, fill, color, head, detail]) => {
      addRect(s, { left: x, top: y, width: w, height: h }, fill, undefined, color, 2);
      addText(s, head, { left: x + 18, top: y + 18, width: w - 36, height: 30 }, { fontSize: 23, bold: true, color });
      addText(s, detail, { left: x + 18, top: y + 53, width: w - 36, height: 44 }, { fontSize: 18, color: C.muted });
    });
    addRect(s, { left: 284, top: 280, width: 96, height: 2 }, C.line);
    addRect(s, { left: 284, top: 404, width: 96, height: 2 }, C.line);
    addRect(s, { left: 714, top: 344, width: 96, height: 2 }, C.line);
    addText(s, "WHEN", { left: 300, top: 250, width: 70, height: 24 }, { fontSize: 14, bold: true, color: C.orange, alignment: "center" });
    addText(s, "HOW STRONG", { left: 286, top: 420, width: 96, height: 24 }, { fontSize: 13, bold: true, color: C.blue, alignment: "center" });
    addText(s, "HOW", { left: 726, top: 312, width: 70, height: 24 }, { fontSize: 14, bold: true, color: C.green, alignment: "center" });

    addRect(s, { left: 64, top: 508, width: 1090, height: 92 }, C.ink);
    addText(s, "Audio determines WHEN the tactile event happens. The stroking model determines HOW the focus moves.", { left: 92, top: 532, width: 1034, height: 52 }, { fontSize: 27, bold: true, color: C.white, alignment: "center", verticalAlignment: "middle" });
    addText(s, "First optimize the basic ultrasonic stroking sensation, then evaluate synchronization again.", { left: 64, top: 626, width: 1090, height: 30 }, { fontSize: 21, bold: true, color: C.blue });
    addFooter(s, 7);
    setNotes(s, "Based on the feedback, I will revise the audio to tactile generation concept. In the old approach, audio features had a strong influence on the focal trajectory. This could cause rapid and unnatural changes in movement speed or position. In the new approach, spectral flux will identify friction events and determine when each stroke begins. RMS or the audio envelope will control only moderate changes in tactile intensity. A separate stroke generator will control how the focal point moves, including speed, range, height, and trajectory. The AUTD will then reproduce a smooth stroking pattern. The main idea is simple: audio determines when an event happens, while the stroking model determines how the focus moves.");
  }

  // Slide 8
  {
    const s = p.slides.add();
    s.background.fill = C.white;
    addHeader(s, "Next Step", "Research plan");
    addText(s, "Improve the basic tactile sensation before another full audio–tactile experiment.", { left: 64, top: 142, width: 1110, height: 42 }, { fontSize: 27, bold: true, color: C.blue });
    const items = [
      ["01", "Improve the friction sound", "Record and select clean, reproducible samples."],
      ["02", "Improve audio–tactile correspondence", "Separate event timing from focal trajectory generation."],
      ["03", "Revise the questionnaire", "Measure emotion, temporal alignment, and stroking similarity separately."],
      ["04", "Optimize ultrasonic stroking", "Test speed, height, amplitude modulation, and intensity in stages."],
      ["05", "Repeat the synchronization experiment", "Use the improved sound and tactile stimulus."],
    ];
    items.forEach(([num, head, detail], i) => {
      const y = 210 + i * 82;
      addText(s, num, { left: 72, top: y, width: 60, height: 30 }, { fontSize: 22, bold: true, color: i === 3 ? C.red : C.orange });
      addText(s, head, { left: 154, top: y, width: 430, height: 30 }, { fontSize: 23, bold: true, color: i === 3 ? C.red : C.ink });
      addText(s, detail, { left: 610, top: y, width: 570, height: 40 }, { fontSize: 20, color: C.muted });
      if (i < 4) addRect(s, { left: 154, top: y + 54, width: 1026, height: 1 }, C.line);
    });
    addFooter(s, 8);
    setNotes(s, "The next stage will focus on the basic tactile sensation before I repeat the complete experiment. First, I will improve the friction sound and remove noise. Second, I will revise the audio and tactile mapping so that the sound controls event timing while the stroke model controls the trajectory. Third, I will simplify the questionnaire and add direct questions about temporal alignment and stroking similarity. Fourth, I will optimize movement speed, focus height, amplitude modulation, and intensity one step at a time. After these changes, I will repeat the synchronization experiment using the improved audio and tactile stimuli. My immediate priority is the ultrasonic stroking sensation because synchronization cannot improve the experience if the basic touch still feels unnatural.");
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
    requiredNativeTableOwnerSlides: [5],
    requiredNativeChartOwnerSlides: [],
    materializeLiteralChartWorkbooks: false,
    workspaceDir,
    candidatePath,
    finalPath,
    pythonExecutable: runtimePython,
    integrityValidatorPath: path.join(skillDir, "container_tools", "inspect_presentation_package_integrity.py"),
    layoutValidatorPath: path.join(skillDir, "container_tools", "inspect_presentation_layout_geometry.py"),
    layoutArgs: [
      "--expected-slide-size-emu", "12192000,6858000",
      "--validate-bullet-geometry",
      "--validate-heading-fit",
      "--require-native-table-slide", "5",
    ],
    fontPolicy: { basis: "design", families: [FONT] },
    verifyArtifactToolImport: true,
    receiptPath: path.join(stagingDir, "XUCAIXIAO_1113a.validation.json"),
  });
  console.log(JSON.stringify({ finalPath, result }, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
