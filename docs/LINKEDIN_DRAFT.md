# LinkedIn follow-up — review before publishing

I recently shared my FastAPI Log Anomaly Detector, and the technical
feedback from Lokesh Jaiswal and Siddharth Dhawan pushed me to make it better,
not just faster on paper.

Here's what changed in V2:

• Per-endpoint and time-of-day baselines.
• Minimum traffic and error-evidence thresholds.
• Historical training separated from evaluation.
• Support for anonymized real Nginx logs.

On a held-out synthetic day/night benchmark, V2 detected all 8 injected
anomalous minutes and reduced false alarm minutes from 63 to 3 (95.2%).
Both versions caught all 8; the night subset had 27 false alarms in V1 and
none in V2. I also processed 13,196 real Nginx requests, though they're
unlabelled, so I can't claim real-world precision or recall.

For the performance feedback, I separated the load generator and API:
FastAPI on a 2-vCPU/8-GB Azure VM, Locust on my Windows laptop. After
the first four runs, I ran 12 staged no-wait trials with CPU, RAM and
network telemetry.

45,780 requests in the staged test. Zero recorded failures.

• V1: 100 users passed the 2s P95 guardrail in both repetitions.
• V2: 50 users passed it in both repetitions.
• At V2 100 users, P95 rose to 3.4s; at V1 200 users, it reached 3.1s.
  The runner stopped further escalation instead of chasing a bigger number.

The interesting part? Average VM CPU at those two guardrail violations
was only 10.7% and 15.3%. That points away from sustained server compute
exhaustion. The larger V2 responses, shared SSH tunnel and variable mobile
network are plausible contributors; the exact bottleneck wasn't isolated.
These are end-to-end results, not FastAPI's maximum capacity.

My biggest learning is that a useful benchmark should tell you where its
claims stop, not just give you a peak requests-per-second number.

Thank you, Lokesh and Siddharth, for the constructive feedback.

Project: https://github.com/shivangss01/Log-anomaly-detector-with-FastAPI-service

#FastAPI #MachineLearning #AnomalyDetection #LoadTesting #Azure #SoftwareEngineering

[Before posting: verify that the V2 branch is published or merged; attach
reports/comparison.png and reports/staged_load_comparison.png; tag both
commenters using LinkedIn's actual mention UI. Review the wording first.]
