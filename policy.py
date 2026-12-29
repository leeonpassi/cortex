"""Train a transparent two-class multinomial naive Bayes dispatch policy."""
import json
import math
import re
from collections import Counter
from pathlib import Path

TRAIN = [
    ['Summarize the article in one sentence', 'Translate this email to English',
     'Extract dates from text', 'Rewrite the note politely', 'Classify sentiment',
     'Format as JSON', 'List three names', 'Fix grammar in this message',
     'Write a short email', 'Convert CSV to JSON', 'Define a word',
     'What is the capital of France', 'Sort the list of dates',
     'Summarize meeting notes', 'Find spelling errors', 'Translate to Hindi'],
    ['Analyze tradeoffs in distributed systems', 'Design a database migration plan',
     'Debug this Python concurrency issue', 'Prove the theorem step by step',
     'Optimize a SQL query for latency', 'Compare algorithms and justify tradeoffs',
     'Diagnose memory leaks', 'Explain the root cause of deadlocks',
     'Implement a concurrent queue', 'Derive a statistical model',
     'Evaluate risks of a migration', 'Reason about consistency failures',
     'Architect a fault tolerant service', 'Analyze this algorithm complexity',
     'Debug race conditions', 'Design experiments to test causal effects']
]
EVAL = [
    ('Summarize the report for my team', 0), ('Translate my note into Italian', 0),
    ('Extract all names and dates', 0), ('Fix spelling in the minutes', 0),
    ('Format the invoice as JSON', 0), ('Classify support tickets', 0),
    ('Write a short welcome message', 0), ('Turn this into bullet points', 0),
    ('Give me a synonym for reliable', 0), ('List the months in order', 0),
    ('Design a distributed job scheduler', 1), ('Prove correctness by induction', 1),
    ('Debug Python memory growth', 1), ('Optimize joins in SQL', 1),
    ('Compare consistency tradeoffs', 1), ('Diagnose a slow database', 1),
    ('Derive the gradient step by step', 1), ('Implement an eviction algorithm', 1),
    ('Find the root cause of this incident', 1), ('Forecast demand under uncertainty', 1)
]
THRESHOLD = .5


def words(text):
    return re.findall('[a-z]+', text.lower())


def train():
    counts = [Counter(w for prompt in group for w in words(prompt)) for group in TRAIN]
    vocab = set(counts[0]) | set(counts[1])
    def logp(i, w):
        return math.log((counts[i][w]+1)/(sum(counts[i].values())+len(vocab)))
    return {w: round(logp(1,w)-logp(0,w), 6) for w in sorted(vocab)}


WEIGHTS = train()


def score(prompt):
    odds = sum(WEIGHTS.get(w, 0) for w in words(prompt))
    return 1/(1+math.exp(-min(40, max(-40, odds))))


def route(prompt, threshold=THRESHOLD):
    return 'deep' if score(prompt) >= threshold else 'fast'


def benchmark(threshold=THRESHOLD):
    rows = [(route(p, threshold)=='deep', label) for p,label in EVAL]
    return dict(cases=len(rows), correct=sum(a==b for a,b in rows),
                deep=sum(a for a,b in rows), missed_deep=sum(b and not a for a,b in rows))


if __name__ == '__main__':
    data = dict(weights=WEIGHTS, cases=EVAL, threshold=THRESHOLD)
    Path(__file__).with_name('policy.js').write_text('const policy='+json.dumps(data)+';\n')
    print(benchmark())
