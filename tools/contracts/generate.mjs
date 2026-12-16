/** Single-process, sequential TypeScript generation through runtime's launcher. */
import { readFile, writeFile } from "node:fs/promises";
import { compile } from "json-schema-to-typescript";

const options = {
  bannerComment: "/* GENERATED from contracts/models; DO NOT EDIT. */",
  enableConstEnums: false,
  unknownAny: false,
  unreachableDefinitions: true,
  additionalProperties: false,
};

export async function generate(manifestFile) {
  const entries = JSON.parse(await readFile(manifestFile, "utf8"));
  const outputs = [];
  for (const entry of entries) {
    const schema = JSON.parse(await readFile(entry.schema, "utf8"));
    // The public alias uses the frozen registry name (including generic DTOs).
    const input = structuredClone({ ...schema, title: entry.name });
    let okName;
    if (entry.generic) {
      if (entry.generic.source_alias !== entry.name || entry.generic.parameter !== "T")
        throw new Error("Unsupported source generic alias");
      const branches = Object.values(input.$defs ?? {}).filter((s) => s.properties?.kind?.const === "ok");
      if (branches.length !== 1) throw new Error("Generic source must have exactly one ok branch");
      const ok = branches[0];
      if (ok.properties.value.$ref !== `#/$defs/${entry.generic.default}`)
        throw new Error("Generic default differs from registry parameterization");
      okName = `${entry.name}Ok`;
      ok.title = okName;
      // This is the generator's native typed override on an execution copy.
      // Published JSON Schema stays bound to the concrete registered instance.
      ok.properties.value = { tsType: "T" };
    }
    let source = await compile(input, entry.name, options);
    if (entry.generic) {
      const alias = new RegExp(`export type ${entry.name} = ([\\s\\S]*?);`);
      const branch = new RegExp(`export interface ${okName} \\{`);
      if (!alias.test(source) || !branch.test(source)) throw new Error("Generic declaration template not found");
      source = source.replace(alias, (_, union) =>
        `export type ${entry.name}<T = ${entry.generic.default}> = ${union.replace(new RegExp(`\\b${okName}\\b`, "g"), `${okName}<T>`)};`);
      source = source.replace(branch, `export interface ${okName}<T> {`);
      // Native generation prunes the now-unreferenced concrete default.
      // Bind the source registry's default to its own generated public type.
      const defaultName = entry.generic.default;
      if (!new RegExp(`export (?:type|interface) ${defaultName}\\b`).test(source))
        source = source.replace(options.bannerComment,
          `${options.bannerComment}\nimport type { ${defaultName} } from "./${defaultName}.js";`);
    }
    await writeFile(entry.output, source, "utf8");
    outputs.push({ name: entry.name, output: entry.output });
  }
  return { count: outputs.length, outputs, options };
}

if (process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href) {
  generate(process.argv[2]).then((r) => process.stdout.write(JSON.stringify(r) + "\n"))
    .catch((e) => { process.stderr.write(e.stack + "\n"); process.exitCode = 1; });
}
