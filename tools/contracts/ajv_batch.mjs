/** Real Draft 2020-12 validation, with local-only references and no coercion. */
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { createHash } from "node:crypto";

const require = createRequire(import.meta.url);
const Ajv2020 = require("ajv/dist/2020.js");
const addFormats = require("ajv-formats");

function refsAreLocal(schema) {
  if (Array.isArray(schema)) return schema.every(refsAreLocal);
  if (schema === null || typeof schema !== "object") return true;
  if (typeof schema.$ref === "string" && !schema.$ref.startsWith("#")) return false;
  return Object.values(schema).every(refsAreLocal);
}

export async function validateBatch(entries) {
  const registryFile = new URL("../../contracts/schemas/common.json", import.meta.url);
  const shared = JSON.parse(await readFile(registryFile, "utf8"));
  const timezoneNames = shared.$defs?.Timezone?.enum;
  if (!Array.isArray(timezoneNames) || timezoneNames.length === 0 ||
      !timezoneNames.every((name) => typeof name === "string") ||
      new Set(timezoneNames).size !== timezoneNames.length)
    throw new Error("The generated source IANA-name registry is missing or malformed");
  const timezoneRegistry = new Set(timezoneNames);
  const timezoneHash = createHash("sha256").update(JSON.stringify(timezoneNames)).digest("hex");
  const ajv = new Ajv2020({ strict: true, allErrors: true, coerceTypes: false,
    useDefaults: false, removeAdditional: false, validateFormats: true });
  addFormats(ajv, { mode: "full" });
  ajv.addFormat("iana-timezone", {
    type: "string",
    validate: (value) => timezoneRegistry.has(value),
  });
  const validators = new Map();
  const results = [];
  for (const entry of entries) {
    let validate;
    try {
      const key = typeof entry.schema === "string" ? entry.schema : JSON.stringify(entry.schema);
      validate = validators.get(key);
      if (!validate) {
        const schema = typeof entry.schema === "string" ?
          JSON.parse(await readFile(entry.schema, "utf8")) : entry.schema;
        if (!refsAreLocal(schema)) throw new Error("Remote/unbundled $ref is forbidden");
        validate = ajv.compile(schema);
        validators.set(key, validate);
      }
      const value = Object.hasOwn(entry, "input") ? entry.input :
        JSON.parse(await readFile(entry.input_file, "utf8"));
      const valid = validate(value);
      results.push({ name: entry.name, valid, error: structuredClone(validate.errors ?? []),
        format_backends: { standard: "ajv-formats full", "iana-timezone": "bundled frozen IANA-name registry" },
        iana_timezone_registry: { source: "contracts/schemas/common.json#/$defs/Timezone/enum",
          sha256: timezoneHash, count: timezoneNames.length } });
    } catch (error) {
      results.push({ name: entry.name, valid: false, error: [{ message: error.message }],
        validator_error: true });
    }
  }
  return results;
}

async function stdin() {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  return input;
}

if (process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href) {
  (async () => {
    const text = process.argv[2] ? await readFile(process.argv[2], "utf8") : await stdin();
    const parsed = JSON.parse(text);
    const entries = Array.isArray(parsed) ? parsed : parsed.cases;
    const result = await validateBatch(entries);
    process.stdout.write(JSON.stringify(result) + "\n");
    if (result.some((r) => r.validator_error)) process.exitCode = 1;
  })().catch((e) => { process.stderr.write(e.stack + "\n"); process.exitCode = 1; });
}
