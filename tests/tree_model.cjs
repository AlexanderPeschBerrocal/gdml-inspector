const assert = require('assert/strict');
const fs = require('fs');
const path = require('path');

const source = fs.readFileSync(path.join(process.argv[2], 'tree.js'), 'utf8');
const {createHierarchyTree, visibilityDecorator, focusBounds} = new Function(
  source + '; return {createHierarchyTree, visibilityDecorator, focusBounds};')();

// More objects under one branch than a function call accepts as arguments.
const count = 300_000;
const node = (path, parentPath, objectId) =>
  ({path, parentPath, name: path, rendered: objectId !== undefined, objectId});
const nodes = [node('world', null), node('world/group', 'world')];
for (let id = 0; id < count; id++) nodes.push(node(`world/group/${id}`, 'world/group', id));
nodes.push(node('world/last', 'world', count));
const tree = createHierarchyTree(null, {nodes, worldPath: 'world'});

const ids = tree.subtreeObjectIds('world');
assert.equal(ids.length, count + 1);
assert.ok(ids.every((id, i) => id === i), 'ids follow the tree order');
assert.deepEqual(tree.subtreeObjectIds('world/group/7'), [7]);
assert.deepEqual(tree.subtreeObjectIds('world/last'), [count]);

// The checkbox of such a branch shows whether its objects are hidden.
const hidden = new Set();
const decorate = visibilityDecorator(() => tree, hidden, () => null, () => true);
const state = path => {
  const check = {};
  decorate(path, {row: {classList: {toggle() {}}}, check}, tree.nodeByPath[path]);
  return check;
};
assert.deepEqual(state('world'), {disabled: false, indeterminate: false, checked: true});
hidden.add(5);
assert.deepEqual(state('world'), {disabled: false, indeterminate: true, checked: false});
for (const id of ids) hidden.add(id);
assert.deepEqual(state('world'), {disabled: false, indeterminate: false, checked: false});

const box = focusBounds(tree, id => ({bbox: [id, 0, 0, id + 1, 1, 1]}), 'world');
assert.deepEqual(box, [0, 0, 0, count + 1, 1, 1]);
