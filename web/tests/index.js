'use strict';
// `node --test web/tests/` loads this file (newer versions of node no longer search a folder by themselves):
// it pulls in every *.test.js beside it. `node --test "web/tests/*.test.js"` runs the same tests file by file.
const fs = require('node:fs');
const path = require('node:path');

for (const name of fs.readdirSync(__dirname).sort()) if (name.endsWith('.test.js')) require(path.join(__dirname, name));
