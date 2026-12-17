import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { FileBlob, PresentationFile } from "@oai/artifact-tool";

const workspaceDir = "/Users/mikieteriri/proj/AUTDtest/FrictionAUTD";
const buildDir = path.join(workspaceDir, ".ppt-build", "1113a_edit_inplace");
const sourcePath = path.join(buildDir, "backup_before_requested_edits.pptx");
const screenshotPath = path.join(buildDir, "amazon_mic_price_source.png");
const renderDir = path.join(buildDir, "render");
const finalDir = path.join(buildDir, "final");
const finalPath = path.join(finalDir, "XUCAIXIAO_1113a_v2.pptx");
const skillDir = "/Users/mikieteriri/.codex/plugins/cache/openai-primary-runtime/presentations/26.1111.10930/skills/presentations";
const runtimePython = "/Users/mikieteriri/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3";

const FONT = "Arial";
const BLACK = "#111111";
const GRAY = "#555555";
const BLUE = "#156082";
const RED = "#C43D3D";

function setText(shape, text, position, style = {}) {
  shape.text = text;
  if (position) shape.position = position;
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

function styleText(shape, style = {}) {
  shape.text.style = {
    typeface: FONT,
    color: BLACK,
    verticalAlignment: "top",
    autoFit: "shrinkText",
    wrap: "square",
    insets: 0,
    ...style,
  };
  return shape;
}

function addText(slide, text, position, style = {}, name = undefined) {
  const shape = slide.shapes.add({
    geometry: "textbox",
    name,
    position,
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  return setText(shape, text, position, style);
}

function addTitle(slide, text) {
  return addText(
    slide,
    text,
    { left: 90, top: 68, width: 1100, height: 62 },
    { fontSize: 43, bold: true, color: BLACK },
    "slide-title",
  );
}

function notes(slide, text) {
  slide.speakerNotes.text = text;
  slide.speakerNotes.setVisible(true);
}

async function imageBytes(filePath) {
  const bytes = await fs.readFile(filePath);
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
}

async function writeBlob(filePath, blob) {
  await fs.writeFile(filePath, new Uint8Array(await blob.arrayBuffer()));
}

async function main() {
  await fs.rm(renderDir, { recursive: true, force: true });
  await fs.rm(finalDir, { recursive: true, force: true });
  await fs.mkdir(renderDir, { recursive: true });
  await fs.mkdir(finalDir, { recursive: true });

  const presentation = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
  const [cover, feedback, microphone, questionnaire, tactile, optimization, mapping, nextStep] = presentation.slides.items;

  // Slide 2: use red only for the summary line.
  styleText(feedback.shapes.items[9], { fontSize: 24, bold: true, color: RED });

  // Slide 3: keep the existing content, reflow it to make room for the product-page screenshot.
  setText(microphone.shapes.items[1], "Problem", { left: 90, top: 150, width: 220, height: 34 }, { fontSize: 28, bold: true, color: BLUE });
  setText(microphone.shapes.items[2], "The sound and the perceived friction position did not always correspond.", { left: 90, top: 194, width: 500, height: 74 }, { fontSize: 23 });
  setText(microphone.shapes.items[3], "Planned solution", { left: 90, top: 284, width: 270, height: 34 }, { fontSize: 28, bold: true, color: BLUE });
  setText(microphone.shapes.items[4], "Use the ordered auriq lite Plus binaural microphone to capture clearer left–right spatial information.", { left: 90, top: 328, width: 500, height: 100 }, { fontSize: 22 });
  setText(microphone.shapes.items[5], "Current status", { left: 90, top: 450, width: 270, height: 34 }, { fontSize: 28, bold: true, color: BLUE });
  setText(microphone.shapes.items[6], "The microphone has been ordered but has not arrived yet.", { left: 90, top: 494, width: 500, height: 70 }, { fontSize: 23, color: RED, bold: true });
  setText(microphone.shapes.items[7], "Further recording and correspondence testing cannot begin until the new device arrives.", { left: 90, top: 574, width: 500, height: 66 }, { fontSize: 21, color: GRAY });
  microphone.images.add({
    blob: await imageBytes(screenshotPath),
    contentType: "image/png",
    alt: "Amazon Japan product page showing the auriq lite Plus binaural microphone and the listed price of JP¥15,800",
    fit: "contain",
    position: { left: 620, top: 165, width: 590, height: 332 },
  });
  notes(
    microphone,
    "The first problem was the mismatch between the sound position and the friction position felt on the arm. To address this, I ordered an auriq lite Plus binaural microphone. The left and right microphones are placed in ear-shaped housings, so the recording should contain clearer spatial information than the previous source. The product page shown here lists the price as 15,800 yen. However, the microphone has not arrived yet. Therefore, I cannot record the new audio or test the spatial correspondence at this stage. After it arrives, I will check the recording quality and then test whether the perceived sound position follows the tactile movement more naturally. Source for the product screenshot and price: Amazon Japan, accessed November 12, 2026, https://www.amazon.co.jp/dp/B0GPRG55KS?th=1",
  );

  // Slide 4: remove Comfortable and replace it with the two requested questions.
  setText(questionnaire.shapes.items[1], "Questionnaire update", { left: 90, top: 158, width: 420, height: 36 }, { fontSize: 28, bold: true, color: BLUE });
  setText(questionnaire.shapes.items[2], "The questionnaire now uses two specific timing questions.", { left: 90, top: 206, width: 1050, height: 48 }, { fontSize: 25, bold: true, color: RED });
  setText(questionnaire.shapes.items[3], "Keep", { left: 90, top: 286, width: 150, height: 34 }, { fontSize: 28, bold: true, color: BLUE });
  setText(questionnaire.shapes.items[4], "Use the same pairwise comparison with two markers on a continuous scale.", { left: 90, top: 330, width: 1050, height: 56 }, { fontSize: 24 });
  setText(questionnaire.shapes.items[5], "New temporal relationship questions", { left: 90, top: 414, width: 620, height: 36 }, { fontSize: 28, bold: true, color: BLUE });
  setText(questionnaire.shapes.items[6], "How satisfying did the temporal relationship between the sound and tactile sensation feel?", { left: 90, top: 462, width: 1090, height: 74 }, { fontSize: 27, bold: true, color: RED });
  setText(questionnaire.shapes.items[7], "How well aligned in time did the sound and tactile sensation feel?", { left: 90, top: 558, width: 1090, height: 70 }, { fontSize: 27, bold: true, color: RED });
  setText(questionnaire.shapes.items[8], "", { left: 90, top: 640, width: 1090, height: 10 }, { fontSize: 1 });
  notes(
    questionnaire,
    "I revised the questionnaire to make the timing evaluation more specific. I replaced the previous general item with two questions about the temporal relationship. I will keep the pairwise comparison format, where participants place two markers on a continuous scale. The first question is: How satisfying did the temporal relationship between the sound and tactile sensation feel? The second question is: How well aligned in time did the sound and tactile sensation feel? The first question evaluates how satisfying the timing relationship feels, while the second asks more directly about perceived temporal alignment.",
  );

  // Slides 5 to 7: use dark blue for smaller headings and red for the key conclusions.
  styleText(tactile.shapes.items[1], { fontSize: 29, bold: true, color: BLUE });
  styleText(tactile.shapes.items[3], { fontSize: 29, bold: true, color: BLUE });
  styleText(tactile.shapes.items[5], { fontSize: 27, bold: true, color: RED });

  for (const index of [1, 3, 5, 7, 9]) {
    styleText(optimization.shapes.items[index], { fontSize: 27, bold: true, color: BLUE });
  }

  styleText(mapping.shapes.items[1], { fontSize: 28, bold: true, color: BLUE });
  styleText(mapping.shapes.items[3], { fontSize: 28, bold: true, color: BLUE });
  styleText(mapping.shapes.items[5], { fontSize: 27, bold: true, color: RED });

  // Insert the new experiment slide immediately before Next Step.
  const { slide: experiment } = presentation.slides.insert({ after: mapping, background: { fill: "#FFFFFF" } });
  addTitle(experiment, "Experiment");
  addText(experiment, "Synchronized condition", { left: 90, top: 166, width: 520, height: 38 }, { fontSize: 29, bold: true, color: BLUE });
  addText(experiment, "Haptic period = auditory-derived period", { left: 90, top: 218, width: 1080, height: 62 }, { fontSize: 31, bold: true });
  addText(experiment, "Condition 5", { left: 90, top: 330, width: 520, height: 38 }, { fontSize: 29, bold: true, color: BLUE });
  addText(experiment, "Haptic period = 2 × auditory-derived period", { left: 90, top: 382, width: 1080, height: 66 }, { fontSize: 36, bold: true, color: RED });
  addText(experiment, "Planned comparison", { left: 90, top: 520, width: 520, height: 38 }, { fontSize: 29, bold: true, color: BLUE });
  addText(experiment, "Condition 5 will be compared directly with the synchronized condition.", { left: 90, top: 570, width: 1080, height: 66 }, { fontSize: 28, bold: true });
  notes(
    experiment,
    "I will add a fifth condition to the experiment. In the synchronized condition, the haptic movement period follows the period derived from the audio. In Condition 5, the haptic period will be twice the auditory-derived period. This keeps a systematic relationship with the sound while making the tactile movement slower. The next pilot experiment will directly compare Condition 5 with the synchronized condition. This comparison will show whether the slower haptic rhythm produces a more convincing stroking sensation while still maintaining a clear relationship with the sound.",
  );

  // The existing Next Step slide is preserved and updated only where the new condition changes the plan.
  setText(nextStep.shapes.items[2], "Record new friction sounds with the binaural microphone after it arrives.", { left: 150, top: 220, width: 980, height: 72 }, { fontSize: 29, bold: true });
  setText(nextStep.shapes.items[4], "Repeat the pilot experiment and compare Condition 5 with the synchronized condition.", { left: 150, top: 368, width: 980, height: 90 }, { fontSize: 29, bold: true, color: RED });
  setText(nextStep.shapes.items[5], "Use the new recordings, the revised questionnaire, and the improved tactile stimulus.", { left: 150, top: 528, width: 950, height: 62 }, { fontSize: 25, color: GRAY });
  notes(
    nextStep,
    "The next step depends on the arrival of the new binaural microphone. After it arrives, I will record new friction sounds with clearer spatial information and check the recording quality. I will then repeat the pilot experiment using the revised questionnaire and the improved tactile stimulus. The new comparison will focus on the synchronized condition and Condition 5, where the haptic period is twice the auditory-derived period.",
  );

  for (const [index, slide] of presentation.slides.items.entries()) {
    const stem = `slide-${String(index + 1).padStart(2, "0")}`;
    await writeBlob(path.join(renderDir, `${stem}.png`), await presentation.export({ slide, format: "png", scale: 1 }));
  }
  await writeBlob(path.join(renderDir, "montage.webp"), await presentation.export({ format: "webp", montage: true }));

  const { finalizePresentation } = await import(
    pathToFileURL(path.join(skillDir, "container_tools", "artifact_tool_utils.mjs")).href
  );
  const stagingDir = path.join(buildDir, "finalizer");
  await fs.rm(stagingDir, { recursive: true, force: true });
  await fs.mkdir(stagingDir, { recursive: true });
  const candidatePath = path.join(stagingDir, "candidate.pptx");
  await (await PresentationFile.exportPptx(presentation)).save(candidatePath);
  const result = await finalizePresentation({
    explicitTotalSlideCount: 9,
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
    fontPolicy: {
      basis: "reference",
      families: [FONT, "等线 Light"],
      referencePath: sourcePath,
      referenceSha256: "345c38e2b66ad1625a12d8a4eb32477ce2bac6ccc14781362fd31702df22a74a",
    },
    verifyArtifactToolImport: true,
    receiptPath: path.join(stagingDir, "XUCAIXIAO_1113a_v2.validation.json"),
  });
  console.log(JSON.stringify({ finalPath, result }, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
