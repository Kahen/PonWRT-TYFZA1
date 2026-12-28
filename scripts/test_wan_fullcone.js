// Exercise the patched overview with the real pinned LuCI Flag.parse().
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const zones = fs.readFileSync(process.argv[2], 'utf8');
const forms = fs.readFileSync(process.argv[3], 'utf8');
const begin = forms.indexOf('\n\tparse(section_id) {', forms.indexOf('const CBIFlagValue ='));
const end = forms.indexOf('\n});', begin);
assert(begin > 0 && end > begin);
const parse = new Function('return ({' + forms.slice(begin, end) + '}).parse')();
const form = { NamedSection: 'named', TypedSection: 'typed', GridSection: 'grid', Flag: 'flag' };

function render(wan, { firewall4 = true, offloading = true } = {}) {
	const sections = [];
	const lan = { '.name': 'cfg002', name: 'lan', masq: '1' };
	const uci = { sections(config, type) {
		assert.equal(config, 'firewall');
		assert.equal(type, 'zone');
		return wan ? [ lan, wan ] : [ lan ];
	} };
	form.Map = class {
		section(kind, id, title, heading) {
			const s = {
				kind, id, title, heading, options: [], tab() {},
				taboption(tab, ...args) { return this.option(...args); },
				option(type, name, label) {
					const flag = { type, name, label, value() {}, depends() {}, parse,
						default: '0', isActive: () => true, isValid: () => true,
						remove(sid) { assert.equal(sid, wan['.name']); delete wan[name]; },
						write(sid, value) { assert.equal(sid, wan['.name']); wan[name] = value; }
					};
					this.options.push(flag);
					return flag;
				}
			};
			sections.push(s);
			return s;
		}
		render() { return sections; }
	};
	const L = {
		hasSystemFeature: key => ({ firewall4, offloading })[key],
		toArray: x => Array.isArray(x) ? x : x == null ? [] : [ x ]
	};
	const view = new Function('view', 'rpc', 'form', 'uci', 'L', '_', 'widgets', 'fwtool', zones)(
		{ extend: v => v }, { declare() {} }, form, uci, L, s => s, {}, { checkLegacySNAT: () => false });
	const result = view.render([[], { getInput() {}, getOutput() {}, getForward() {} }]);
	const found = result.flatMap(s => s.options.filter(o => o.name === 'fullcone').map(o => [s, o]));
	if (!wan || !firewall4) {
		assert.equal(found.length, 0);
		return;
	}
	assert.equal(found.length, 1);
	const [[s, o]] = found;
	assert.deepEqual([s.kind, s.id, s.title, s.addremove], ['named', wan['.name'], 'zone', false]);
	assert.equal(s.heading, 'Full Cone NAT (IPv4)');
	assert.equal(o.type, 'flag');
	assert.equal(o.label, 'Enable Full Cone NAT on WAN');
	assert(!o.modalonly && o.rmempty);
	assert(result.indexOf(s) < result.findIndex(x => x.id === 'zone' && x.kind === 'grid'));
	if (offloading)
		assert(result.indexOf(s) < result.findIndex(x => x.title === 'Routing/NAT Offloading'));
	return o;
}

(async () => {
	render(null);
	render({ name: 'wan' }, { firewall4: false });
	for (const id of [ 'wan', 'cfg03dc81' ]) {
		const wan = { '.name': id, name: 'wan', masq: '1', masq_src: [], masq_dest: '' };
		const initial = { ...wan };
		for (const value of ['1', '0']) {
			const flag = render(wan, { offloading: value === '0' });
			assert.equal(flag.readonly, undefined); // Follow map ACL.
			assert.equal(wan.fullcone, value === '1' ? undefined : '1');
			flag.formvalue = () => value;
			await flag.parse(id);
		}
		assert.deepEqual(wan, initial);
		for (const restriction of [{masq:'0'}, {masq:undefined}, {family:'ipv6'},
			{masq_src:'lan'}, {masq_dest:['', '!198.51.100.0/24']}]) {
			const zone = { ...wan, fullcone:'1', ...restriction };
			const original = { ...zone };
			const flag = render(zone);
			assert.equal(flag.readonly, true);
			flag.formvalue = () => '0';
			await flag.parse(id);
			assert.deepEqual(zone, original);
		}
	}
	console.log('PASS WAN overview visibility, UCI Flag persistence, disabled restrictions and ACL inheritance');
})().catch(err => { console.error(err); process.exitCode = 1; });
