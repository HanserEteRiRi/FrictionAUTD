import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { FileBlob, PresentationFile } from "@oai/artifact-tool";

const workspaceDir = "/Users/mikieteriri/proj/AUTDtest/FrictionAUTD";
const skillDir = "/Users/mikieteriri/.codex/plugins/cache/openai-primary-runtime/presentations/26.1111.10930/skills/presentations";
const runtimePython = "/Users/mikieteriri/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3";
const buildDir = path.join(workspaceDir, ".ppt-build/1113a_notes_edit_20261113");
const sourcePath = path.join(buildDir, "input/XUCAIXIAO_1113a_v2_before.pptx");
const candidatePath = path.join(buildDir, "work/candidate.pptx");
const finalPath = path.join(buildDir, "final/XUCAIXIAO_1113a_v2_notes_updated.pptx");

const notesText =
  "Based on stroking-related studies, a movement speed of around 80 millimeters per second seems most suitable. " +
  "I kept the same movement length and used slower stroking audio instead. " +
  "A focus directly on the skin felt itchy to some participants, so I moved it 30 millimeters above the skin, which felt more comfortable. " +
  "Static modulation also felt too smooth, so I added amplitude modulation to make the sensation slightly rougher. " +
  "After testing several frequencies, I selected 10 hertz for now. " +
  "Next, I will compare several modulation settings in a pilot experiment to find which one feels most like friction.";

async function writeBlob(filePath, blob) {
  await fs.writeFile(filePath, new Uint8Array(await blob.arrayBuffer()));
}

const presentation = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
if (presentation.slides.items.length !== 9) {
  throw new Error(`Expected 9 slides, found ${presentation.slides.items.length}`);
}

const targetSlide = presentation.slides.items[4];
const beforeInspect = await presentation.inspect({
  kind: "slide,textbox,shape,notes",
  search: "Improving the Ultrasonic Stroking Sensation",
  maxChars: 8000,
});
if (!beforeInspect.ndjson.includes("Improving the Ultrasonic Stroking Sensation")) {
  throw new Error("Could not verify the target slide title.");
}

await writeBlob(path.join(buildDir, "work/slide-05-before.png"), await presentation.export({ slide: targetSlide, format: "png", scale: 2 }));
targetSlide.speakerNotes.text = notesText;
targetSlide.speakerNotes.setVisible(true);
if (targetSlide.speakerNotes.text !== notesText) {
  throw new Error("Speaker-note text was not set exactly.");
}
await writeBlob(path.join(buildDir, "work/slide-05-after.png"), await presentation.export({ slide: targetSlide, format: "png", scale: 2 }));
await writeBlob(path.join(buildDir, "work/deck-after.webp"), await presentation.export({ format: "webp", montage: true, scale: 1 }));

await (await PresentationFile.exportPptx(presentation)).save(candidatePath);

const { finalizePresentation } = await import(pathToFileURL(
  path.join(skillDir, "container_tools/artifact_tool_utils.mjs"),
).href);

await finalizePresentation({
  workspaceDir,
  candidatePath,
  finalPath,
  pythonExecutable: runtimePython,
  integrityValidatorPath: path.join(skillDir, "container_tools/inspect_presentation_package_integrity.py"),
  layoutValidatorPath: path.join(skillDir, "container_tools/inspect_presentation_layout_geometry.py"),
  layoutArgs: [
    "--expected-slide-size-emu", "12192000,6858000",
    "--validate-bullet-geometry",
    "--validate-heading-fit",
  ],
  explicitTotalSlideCount: 9,
  requiredNativeTableOwnerSlides: [],
  requiredNativeChartOwnerSlides: [],
  verifyArtifactToolImport: true,
  receiptPath: path.join(buildDir, "work/XUCAIXIAO_1113a_v2_notes_updated.validation.json"),
});

console.log(JSON.stringify({
  finalPath,
  targetSlide: 5,
  notesText,
  beforeInspect: beforeInspect.ndjson,
}, null, 2));
