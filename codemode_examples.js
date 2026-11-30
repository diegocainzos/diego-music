// Example 1: Programmatic tool access
// Reading multiple files using tools.read inside codemode
const readme = await tools.read({ path: 'README.md', offset: null, limit: 10 });
const packageJson = await tools.read({ path: 'package.json', offset: null, limit: 10 });
console.log('README first 10 lines:', readme);
console.log('package.json first 10 lines:', packageJson);

// Example 2: Parallel execution with Promise.allSettled
const [readmeResult, packageResult, gitlogResult] = await Promise.allSettled([
  tools.read({ path: 'README.md', offset: null, limit: 5 }),
  tools.read({ path: 'package.json', offset: null, limit: 5 }),
  tools.bash({ command: 'git log --oneline -5', timeout: 10 })
]);

readmeResult.status === 'fulfilled' && console.log('README:', readmeResult.value);
packageResult.status === 'fulfilled' && console.log('package.json:', packageResult.value);
gitlogResult.status === 'fulfilled' && console.log('Git log:', gitlogResult.value);

// Example 3: Output processing/filtering
// Find all .ts files and filter those containing a specific keyword
const tsFiles = await tools.find({ pattern: '**/*.ts', limit: 100 });
const filesArray = tsFiles.trim().split('\n').filter(Boolean);
const matchingFiles = [];

for (const file of filesArray) {
  const content = await tools.read({ path: file, offset: null, limit: 50 });
  if (content.includes('export')) {
    matchingFiles.push(file);
  }
}
console.log('TS files with export:', matchingFiles);

// Example 4: Async/await syntax for sequential operations
async function processConfig() {
  try {
    const config = await tools.read({ path: 'config.json', offset: null, limit: 30 });
    const parsed = JSON.parse(config);
    const updated = { ...parsed, version: '2.0.0' };
    await tools.write({ path: 'config.json', content: JSON.stringify(updated, null, 2) });
    console.log('Config updated');
  } catch (err) {
    console.error('Error processing config:', err);
  }
}
await processConfig();

// Example 5: Reusability with store/load across codemode calls
// Store a value for later use
store('lastTimestamp', Date.now());
// In a subsequent codemode call you could retrieve it:
// const timestamp = load('lastTimestamp');

/*
=== CONS EXAMPLES (demonstrating limitations/workarounds) ===

1. Sandbox restrictions - no direct Node APIs
// This would NOT work in codemode:
// const fs = require('fs');
// Instead use tools:
const content = await tools.read({ path: 'somefile.txt', offset: null, limit: 100 });

2. Output size limits - truncation of large results
// Large file read gets truncated to 2000 lines or 50KB
const bigLog = await tools.read({ path: 'huge.log', offset: null, limit: 2000 });
// To get full file, you must paginate:
let allContent = '';
let offset = 1;
let limit = 500;
while (true) {
  const chunk = await tools.read({ path: 'huge.log', offset, limit });
  if (!chunk || chunk.length === 0) break;
  allContent += chunk + '\n';
  offset += limit;
}

// 3. Learning curve - need to know tool API signatures
// Instead of familiar glob patterns, you must pass them as options:
const tsFiles = await tools.find({ pattern: 'src/**/*.ts', limit: 50 });

4. Debugging limitations - limited console output
// console.log works but no debugger or stack traces as in Node
try {
  // some operation
} catch (e) {
  console.error('Error:', e); // only message, limited stack
}

// 5. Dependency on tool availability
// If a tool is removed or renamed, your codemode breaks
// Always wrap in try/catch and check for null/undefined results
*/