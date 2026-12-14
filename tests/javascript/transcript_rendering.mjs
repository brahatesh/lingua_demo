import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

class Node {
    constructor(tag = null, text = '') {
        this.tag = tag;
        this.data = text;
        this.children = [];
        this.className = '';
        this.dataset = {};
    }

    get textContent() {
        if (this.tag === null) return this.data;
        return this.children.map(child => child.textContent).join('');
    }

    set textContent(value) {
        if (this.tag === null) this.data = String(value);
        else this.children = value ? [new Node(null, String(value))] : [];
    }

    appendChild(child) {
        if (child.tag === '#fragment') {
            this.children.push(...child.children);
            child.children = [];
        } else {
            this.children.push(child);
        }
        return child;
    }

    append(...children) {
        children.forEach(child => this.appendChild(child));
    }

    replaceChildren(...children) {
        this.children = [];
        children.forEach(child => this.appendChild(child));
    }
}

const document = {
    createElement: tag => new Node(tag),
    createTextNode: text => new Node(null, text),
    createDocumentFragment: () => new Node('#fragment')
};

const source = fs.readFileSync(new URL('../../src/lingua/transcript_rendering.js', import.meta.url), 'utf8');
vm.runInThisContext(`${source}\nglobalThis.createTranscriptRendererForTest = createTranscriptRenderer;`);

const descendants = node => node.children.flatMap(child => [child, ...descendants(child)]);
const byClass = (node, className) => descendants(node).filter(child => child.className === className);
const learner = (turnId, text) => {
    const entry = new Node('li');
    entry.className = 'learner';
    entry.dataset.turnId = String(turnId);
    entry.dataset.originalText = text;
    entry.textContent = `You: ${text}`;
    return entry;
};
const correction = (overrides = {}) => ({
    turn_id: 1,
    skill_id: 'past_tense',
    skill_name: 'Past tense usage',
    evidence: 'goed',
    correction: 'went',
    start: 2,
    end: 6,
    replacement_start: 2,
    replacement_end: 6,
    ...overrides
});
const item = (original, corrections, suggestedResponse, overrides = {}) => ({
    turn_id: 1,
    original_response: original,
    input_modality: 'text',
    corrections,
    suggested_response: suggestedResponse,
    ...overrides
});

const render = (entries, feedbackItems, coverage = {}) => {
    const logs = [];
    const messages = {
        querySelectorAll: selector => {
            assert.equal(selector, 'li.learner[data-turn-id]');
            return entries;
        }
    };
    const transcriptDetails = {open: false};
    const logger = {
        warn: (message, context) => logs.push({level: 'warn', message, context}),
        error: (message, context) => logs.push({level: 'error', message, context})
    };
    const renderer = createTranscriptRendererForTest({document, messages, transcriptDetails, logger});
    const result = renderer.annotateTranscript({
        transcript_feedback: feedbackItems,
        assessed_turn_ids: coverage.assessed || entries.map(entry => Number(entry.dataset.turnId)),
        unassessed_turn_ids: coverage.unassessed || []
    });
    return {result, logs, transcriptDetails};
};

{
    const entry = learner(1, 'I goed home');
    const output = render([entry], [item('I goed home', [correction()], 'I went home')]);
    assert.equal(output.result.failed, 0);
    assert.deepEqual(byClass(entry, 'transcript-error').map(node => node.textContent), ['goed']);
    assert.deepEqual(byClass(entry, 'transcript-fix').map(node => node.textContent), ['went']);
    assert.equal(entry.dataset.originalText, 'I goed home');
}

{
    const original = 'I goed and buyed food';
    const corrections = [
        correction(),
        correction({evidence: 'buyed', correction: 'bought', start: 11, end: 16,
            replacement_start: 11, replacement_end: 17})
    ];
    const entry = learner(1, original);
    render([entry], [item(original, corrections, 'I went and bought food')]);
    assert.deepEqual(byClass(entry, 'transcript-error').map(node => node.textContent), ['goed', 'buyed']);
    assert.deepEqual(byClass(entry, 'mapping').map(node => node.textContent), [
        'Past tense usage: goed → went',
        'Past tense usage: buyed → bought'
    ]);
}

{
    const entry = learner(1, 'I goed home');
    const nested = [correction(), correction({
        skill_id: 'sentence_structure',
        skill_name: 'Sentence structure',
        evidence: 'goed home',
        correction: 'went home',
        start: 2,
        end: 11,
        replacement_start: null,
        replacement_end: null
    })];
    const output = render([entry], [item('I goed home', nested, null)]);
    assert.equal(output.result.failed, 0);
    assert.deepEqual(byClass(entry, 'transcript-error').map(node => node.textContent), ['goed home']);
    assert.equal(byClass(entry, 'mapping').length, 2);
    assert.match(entry.textContent, /Corrections overlap/);
    assert.equal(byClass(entry, 'transcript-fix').length, 0);
}

{
    const original = '🙂 I goed home';
    const entry = learner(1, original);
    const unicodeCorrection = correction({start: 4, end: 8, replacement_start: 4, replacement_end: 8});
    render([entry], [item(original, [unicodeCorrection], '🙂 I went home')]);
    assert.deepEqual(byClass(entry, 'transcript-error').map(node => node.textContent), ['goed']);
}

{
    const first = learner(1, 'I goed home');
    const second = learner(2, 'She go home');
    const invalid = correction({start: 20, end: 24});
    const secondCorrection = correction({
        turn_id: 2,
        skill_id: 'subject_verb_agreement',
        skill_name: 'Subject-verb agreement',
        evidence: 'go',
        correction: 'goes',
        start: 4,
        end: 6,
        replacement_start: 4,
        replacement_end: 8
    });
    const output = render([first, second], [
        item('I goed home', [invalid], 'I went home'),
        item('She go home', [secondCorrection], 'She goes home', {turn_id: 2})
    ]);
    assert.equal(output.result.failed, 1);
    assert.equal(output.result.annotated, 1);
    assert.equal(first.textContent, 'You: I goed home');
    assert.deepEqual(byClass(second, 'transcript-fix').map(node => node.textContent), ['goes']);
    assert.equal(output.logs[0].context.turnId, '1');
    assert.equal(output.logs[0].context.correctionCount, 1);
    assert.equal('original' in output.logs[0].context, false);
}

{
    const entry = learner(1, 'I goed home');
    const mismatch = correction({evidence: 'good'});
    const output = render([entry], [item('I goed home', [mismatch], 'I went home')]);
    assert.equal(output.result.failed, 1);
    assert.equal(entry.textContent, 'You: I goed home');
}

{
    const entry = learner(1, 'I goed home');
    const feedback = item('I goed home', [correction()], 'I went home');
    render([entry], [feedback]);
    render([entry], [feedback]);
    assert.equal(byClass(entry, 'assessment-feedback').length, 1);
    assert.equal(entry.textContent.match(/Suggested correction:/g).length, 1);
}

{
    const entry = learner(1, '<b>I</b> goed');
    const htmlCorrection = correction({start: 9, end: 13, replacement_start: 9, replacement_end: 20,
        correction: '<i>went</i>'});
    render([entry], [item('<b>I</b> goed', [htmlCorrection], '<b>I</b> <i>went</i>')]);
    assert.equal(byClass(entry, 'transcript-error')[0].textContent, 'goed');
    assert.match(entry.textContent, /<i>went<\/i>/);
    assert.equal(descendants(entry).some(node => node.tag === 'i' || node.tag === 'b'), false);
}

{
    const first = learner(1, 'Hello');
    const second = learner(2, 'I goed home');
    render([first, second], [], {assessed: [1], unassessed: [2]});
    assert.match(first.textContent, /No errors identified/);
    assert.match(second.textContent, /Not assessed/);
}

if (process.argv.includes('--stdin-payload')) {
    const stdin = fs.readFileSync(0, 'utf8').trim();
    assert.ok(stdin, 'Expected JSON payload on stdin with --stdin-payload');
    const payload = JSON.parse(stdin);
    const entry = learner(payload.turn_id, payload.original_response);
    const output = render([entry], [payload]);
    assert.equal(output.result.failed, 0);
    assert.equal(byClass(entry, 'assessment-feedback').length, 1);
    assert.equal(byClass(entry, 'mapping').length, payload.corrections.length);
}

console.log('Transcript rendering JavaScript tests passed.');
