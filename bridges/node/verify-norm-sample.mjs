// Independent reader for the .NET provider's bundled three-row norm example.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';

const receipt = JSON.parse(readFileSync(process.argv[2] ?? 0, 'utf8'));
assert.equal(receipt.schema_version, 'tdc.receipt.v1');
assert.equal(receipt.capability_id, 'dotnet-tensor-l2norm-v1');
assert.equal(receipt.status, 'OK');
assert.equal(receipt.runtime.canonicalization, 'rfc8785-jcs');

const { normalized, row_norms } = receipt.outputs;
assert.deepEqual(Object.keys(receipt.outputs).sort(), ['normalized', 'row_norms']);
assert.deepEqual(row_norms, [5, 3, 0]);
const expected = [[3 / 5, 4 / 5, 0], [1 / 3, 2 / 3, 2 / 3], [0, 0, 0]];
assert.equal(normalized.length, expected.length);
for (const [index, row] of normalized.entries()) {
  assert.ok(Array.isArray(row));
  assert.equal(row.length, 3);
  row.forEach((value, column) => {
    assert.ok(Number.isFinite(value) && Math.abs(value - expected[index][column]) <= 1e-12);
  });
}

// These two keys are in canonical order and all their descendants are numeric arrays.
const bytes = JSON.stringify({ normalized, row_norms });
const digest = createHash('sha256').update(bytes, 'utf8').digest('hex');
assert.equal(digest, receipt.output_sha256);
console.log(`Verified three rows, norms [5, 3, 0], and SHA-256 ${digest}`);
