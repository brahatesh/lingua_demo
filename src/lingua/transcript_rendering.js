const createTranscriptRenderer = ({document, messages, transcriptDetails, logger}) => {
    const codePoints = value => Array.from(value || '');

    const spanMatches = (textValue, span, startKey, endKey, expected) => {
        const characters = codePoints(textValue);
        const begin = span[startKey];
        const finish = span[endKey];
        return Number.isInteger(begin) &&
            Number.isInteger(finish) &&
            begin >= 0 &&
            begin < finish &&
            finish <= characters.length &&
            characters.slice(begin, finish).join('') === expected;
    };

    const overlaps = spans => {
        let end = -1;
        for (const span of [...spans].sort((left, right) => left.start - right.start || left.end - right.end)) {
            if (span.start < end) return true;
            end = Math.max(end, span.end);
        }
        return false;
    };

    const mergeHighlightSpans = spans => {
        const merged = [];
        for (const span of [...spans].sort((left, right) => left.start - right.start || left.end - right.end)) {
            const previous = merged.at(-1);
            if (previous && span.start < previous.end) {
                previous.end = Math.max(previous.end, span.end);
            } else {
                merged.push({start: span.start, end: span.end});
            }
        }
        return merged;
    };

    const appendMarkedText = (parent, textValue, spans, startKey, endKey, className) => {
        const characters = codePoints(textValue);
        let cursor = 0;
        for (const span of spans) {
            const begin = span[startKey];
            const finish = span[endKey];
            if (!Number.isInteger(begin) || !Number.isInteger(finish) ||
                begin < cursor || finish > characters.length || begin >= finish) {
                throw new Error('Invalid transcript display span.');
            }
            parent.appendChild(document.createTextNode(characters.slice(cursor, begin).join('')));
            const mark = document.createElement('mark');
            mark.className = className;
            mark.textContent = characters.slice(begin, finish).join('');
            parent.appendChild(mark);
            cursor = finish;
        }
        parent.appendChild(document.createTextNode(characters.slice(cursor).join('')));
    };

    const appendMappings = (box, corrections) => {
        for (const correction of corrections) {
            const mapping = document.createElement('p');
            mapping.className = 'mapping';
            mapping.textContent = `${correction.skill_name}: ${correction.evidence} → ${correction.correction}`;
            box.appendChild(mapping);
        }
    };

    const feedbackBox = (item, validCorrections, hasOverlap) => {
        const box = document.createElement('div');
        box.className = 'assessment-feedback';
        const replacementSpansValid = item.suggested_response && !hasOverlap &&
            validCorrections.length === item.corrections.length &&
            validCorrections.every(correction => spanMatches(
                item.suggested_response,
                correction,
                'replacement_start',
                'replacement_end',
                correction.correction
            ));
        if (replacementSpansValid) {
            const label = document.createElement('p');
            label.className = 'feedback-label';
            label.textContent = 'Suggested correction:';
            const corrected = document.createElement('p');
            appendMarkedText(
                corrected,
                item.suggested_response,
                validCorrections,
                'replacement_start',
                'replacement_end',
                'transcript-fix'
            );
            box.append(label, corrected);
        } else {
            const note = document.createElement('p');
            note.textContent = hasOverlap
                ? 'Corrections overlap. Review each suggestion separately.'
                : 'Complete suggested response unavailable. Review each suggestion separately.';
            box.appendChild(note);
        }
        appendMappings(box, validCorrections);
        if (item.input_modality === 'voice') {
            const voiceNote = document.createElement('p');
            voiceNote.className = 'assessment-note';
            voiceNote.textContent = 'Corrections apply to recognized transcript, not pronunciation.';
            box.appendChild(voiceNote);
        }
        return box;
    };

    const originalFragment = original => {
        const fragment = document.createDocumentFragment();
        fragment.appendChild(document.createTextNode('You: '));
        fragment.appendChild(document.createTextNode(original));
        return fragment;
    };

    const renderItem = (entry, item, assessed, unassessed) => {
        const turnId = entry.dataset.turnId;
        const original = entry.dataset.originalText || '';
        if (!item) {
            const fragment = originalFragment(original);
            const note = document.createElement('div');
            note.className = 'assessment-note';
            if (unassessed.has(turnId)) {
                note.textContent = 'Not assessed because this assessment batch did not complete.';
            } else if (assessed.has(turnId)) {
                note.textContent = 'No errors identified in this assessment.';
            }
            if (note.textContent) fragment.appendChild(note);
            return {fragment, failed: false, correctionCount: 0, hasOverlap: false};
        }
        if (item.original_response !== original) {
            throw new Error('Transcript response no longer matches learner turn.');
        }
        const corrections = Array.isArray(item.corrections) ? item.corrections : [];
        const validCorrections = corrections.filter(correction => spanMatches(
            original,
            correction,
            'start',
            'end',
            correction.evidence
        ) && typeof correction.correction === 'string' && correction.correction.length > 0);
        const invalidCount = corrections.length - validCorrections.length;
        const hasOverlap = overlaps(validCorrections);
        if (!validCorrections.length) {
            throw new Error('No valid transcript correction spans.');
        }
        const fragment = document.createDocumentFragment();
        fragment.appendChild(document.createTextNode('You: '));
        appendMarkedText(
            fragment,
            original,
            mergeHighlightSpans(validCorrections),
            'start',
            'end',
            'transcript-error'
        );
        fragment.appendChild(feedbackBox(item, validCorrections, hasOverlap));
        return {
            fragment,
            failed: invalidCount > 0,
            correctionCount: corrections.length,
            hasOverlap
        };
    };

    const fallback = (entry, item) => {
        const original = entry.dataset.originalText || '';
        const fragment = originalFragment(original);
        const corrections = Array.isArray(item && item.corrections) ? item.corrections : [];
        const validCorrections = corrections.filter(correction => spanMatches(
            original,
            correction,
            'start',
            'end',
            correction.evidence
        ) && typeof correction.correction === 'string' && correction.correction.length > 0);
        if (validCorrections.length) {
            const box = document.createElement('div');
            box.className = 'assessment-feedback';
            const note = document.createElement('p');
            note.textContent = 'Highlights unavailable. Review each suggestion separately.';
            box.appendChild(note);
            appendMappings(box, validCorrections);
            fragment.appendChild(box);
        }
        entry.replaceChildren(fragment);
    };

    const annotateTranscript = feedback => {
        const correctionsByTurn = new Map(
            (feedback.transcript_feedback || []).map(item => [String(item.turn_id), item])
        );
        const assessed = new Set((feedback.assessed_turn_ids || []).map(String));
        const unassessed = new Set((feedback.unassessed_turn_ids || []).map(String));
        const result = {annotated: 0, failed: 0};
        for (const entry of messages.querySelectorAll('li.learner[data-turn-id]')) {
            const turnId = entry.dataset.turnId;
            const item = correctionsByTurn.get(turnId);
            let context = {
                turnId,
                correctionCount: Array.isArray(item && item.corrections) ? item.corrections.length : 0,
                spansOverlap: false,
                operation: 'construct annotation'
            };
            try {
                const rendered = renderItem(entry, item, assessed, unassessed);
                context = {...context, spansOverlap: rendered.hasOverlap};
                entry.replaceChildren(rendered.fragment);
                result.annotated += 1;
                if (rendered.failed) {
                    result.failed += 1;
                    logger.warn('Transcript annotation skipped invalid correction spans.', context);
                }
            } catch (exception) {
                result.failed += 1;
                logger.error('Transcript annotation failed.', {...context, exception});
                try {
                    fallback(entry, item);
                } catch (fallbackException) {
                    logger.error('Transcript annotation fallback failed.', {
                        ...context,
                        operation: 'construct fallback',
                        exception: fallbackException
                    });
                }
            }
        }
        transcriptDetails.open = true;
        return result;
    };

    return {annotateTranscript, mergeHighlightSpans};
};
