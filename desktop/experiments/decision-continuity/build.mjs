import { build } from 'vite';
import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const output=process.argv[2];
if (!output) throw new Error('Pass an isolated output directory.');
await build({configFile:false,define:{"process.env.NODE_ENV":JSON.stringify("production")},build:{
  outDir:output,emptyOutDir:false,lib:{entry:fileURLToPath(new URL('fixture.tsx',import.meta.url)),
    name:'DecisionContinuity',formats:['iife'],fileName:()=> 'trial.js',cssFileName:'trial'}}});
await writeFile(join(output,'index.html'),'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Fictional decision fixture</title><link rel="stylesheet" href="./trial.css"></head><body><div id="root"></div><script src="trial.js"></script></body></html>');
