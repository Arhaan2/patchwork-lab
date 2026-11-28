window.PATCHWORK_REPLAY = {
  "title": "Patchwork Lab",
  "seed": 17,
  "depth": 8,
  "leaves": 1000,
  "budget": 24,
  "outcome": "Verified",
  "frames": [
    {
      "kind": "report",
      "label": "Failed policy check",
      "detail": "The retention contract check failed at component-06a6.",
      "data": {
        "version": "patchwork-1",
        "seed": 17,
        "depth": 8,
        "leaves": 1000,
        "family": "retention",
        "component": "component-06a6",
        "fixture": {
          "requested_days": 0
        },
        "expected": 0,
        "actual": 13,
        "summary": "The retention contract check failed at component-06a6."
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect component",
      "detail": "component-06a6",
      "data": {
        "component": "component-06a6",
        "parent": "unit-1ea3",
        "children": [],
        "source": null,
        "contract": null
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect component",
      "detail": "unit-1ea3",
      "data": {
        "component": "unit-1ea3",
        "parent": "group-0eb3",
        "children": [
          "component-1653",
          "component-06a6",
          "component-16f9"
        ],
        "source": null,
        "contract": null
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect component",
      "detail": "group-0eb3",
      "data": {
        "component": "group-0eb3",
        "parent": "package-02f6",
        "children": [
          "unit-1dfd",
          "unit-0e50",
          "unit-1ea3",
          "unit-0ef6"
        ],
        "source": null,
        "contract": null
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect component",
      "detail": "package-02f6",
      "data": {
        "component": "package-02f6",
        "parent": "service-1c69",
        "children": [
          "group-0eb3",
          "group-1f06"
        ],
        "source": null,
        "contract": null
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect component",
      "detail": "service-1c69",
      "data": {
        "component": "service-1c69",
        "parent": "portfolio-1874",
        "children": [
          "package-02f6",
          "package-1349"
        ],
        "source": null,
        "contract": null
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect component",
      "detail": "portfolio-1874",
      "data": {
        "component": "portfolio-1874",
        "parent": "division-1525",
        "children": [
          "service-1c69",
          "service-0cbc"
        ],
        "source": null,
        "contract": null
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect component",
      "detail": "division-1525",
      "data": {
        "component": "division-1525",
        "parent": "workspace-1322",
        "children": [
          "portfolio-17ce",
          "portfolio-0821",
          "portfolio-1874"
        ],
        "source": null,
        "contract": null
      }
    },
    {
      "kind": "inspect",
      "label": "Inspect policy source",
      "detail": "workspace-1322",
      "data": {
        "component": "workspace-1322",
        "parent": null,
        "children": [
          "division-147f",
          "division-04d2",
          "division-1525",
          "division-0578"
        ],
        "source": "def apply_policy(sample):\n    return max(sample[\"requested_days\"], 13)\n",
        "contract": {
          "family": "retention",
          "parameter": 13,
          "description": "Return the requested retention in days, capped at 13 days."
        }
      }
    },
    {
      "kind": "verify",
      "label": "Preview fixture",
      "detail": "Evaluate the reported fixture for component-06a6.",
      "data": {
        "passed": true,
        "expected": 0,
        "actual": 0,
        "fixture": {
          "requested_days": 0
        }
      }
    },
    {
      "kind": "patch",
      "label": "Submit source repair",
      "detail": "workspace-1322",
      "data": {
        "source": "def apply_policy(sample):\n    return min(sample[\"requested_days\"], 13)\n",
        "evidence": [
          "component-06a6",
          "unit-1ea3",
          "group-0eb3",
          "package-02f6",
          "service-1c69",
          "portfolio-1874",
          "division-1525",
          "workspace-1322"
        ]
      }
    },
    {
      "kind": "verify",
      "label": "Regression verdict",
      "detail": "The grader evaluated the submitted repair.",
      "data": {
        "passed": true,
        "checks": 178,
        "failures": 0,
        "reason": "All contract and preservation checks passed."
      }
    }
  ]
};
