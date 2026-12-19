"""Verify the vendored UI contract and autonomous deterministic entrypoint."""
import hashlib, json, re
from pathlib import Path
p=Path('.')
meta=json.loads((p/'.nikas-ui-standard.json').read_text())
for path, expected in [(meta['refresh_action_feedback']['contract_path'],meta['refresh_action_feedback']['sha256']),(meta['hero_header_contract_path'],meta['hero_header_contract_sha256']),(meta['standard_path'],meta['standard_sha256']),(meta['navigation_contract_path'],meta['navigation_contract_sha256']),(meta['shell_source']['path'],meta['shell_source']['sha256'])]:
 assert hashlib.sha256((p/path).read_bytes()).hexdigest()==expected, f'Checksum mismatch: {path}'
bundle=(p/meta['production_entrypoint']).read_text()
assert not re.search(r'^\s*(?:import|export)\s',bundle,re.M)
assert not re.search(r'\bimport\s*\(',bundle)
assert bundle.count("customElements.define('nikas-notifications-panel'")==1
assert f"UI v{meta['ui_version']} / " in bundle
assert json.loads((p/'custom_components/nikas_notifications/manifest.json').read_text())['version']==meta['ui_version']
assert json.loads((p/'panel_contract.json').read_text())['ui_version']==meta['ui_version']
assert json.loads((p/'custom_components/nikas_notifications/panel_manifest.json').read_text())['ui_version']==meta['ui_version']
print('UI checksums, version and autonomous bundle verified')
