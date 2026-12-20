import {readFile,writeFile} from 'node:fs/promises';
const files=['templates/shell_v2/nikas-specialized-shell.js','custom_components/nikas_notifications/frontend/src/zoom-controller.js','custom_components/nikas_notifications/frontend/src/panel.js'];
const target='custom_components/nikas_notifications/frontend/notifications-panel.js';
const bundle='/* NikaS Notifications UI v0.1.0-beta005; generated, do not edit. */\n'+(await Promise.all(files.map(async f=>`\n// BEGIN ${f}\n${(await readFile(f,'utf8')).trim()}\n// END ${f}\n`))).join('');
if(process.argv.includes('--check')){if(await readFile(target,'utf8').catch(()=> '')!==bundle)throw Error('Bundle differs: run npm run build');console.log('Bundle synchronized');}else{await writeFile(target,bundle);console.log('Bundle built');}
