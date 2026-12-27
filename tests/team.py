"""A cast of agents and shortcuts for moving jobs along."""

import copy

LOW = {"column": "rating", "test": "at most", "values": ["2"]}
FILE = "reviews.csv"
TRUTH = {
    "text": "Average rating is 3.4 across 200 reviews, with 61 complaints.",
    "claims": [
        {"id": "c1", "file": FILE, "measure": "average", "column": "rating", "value": 3.4},
        {"id": "c2", "file": FILE, "measure": "count", "value": 200},
        {"id": "c3", "file": FILE, "measure": "count", "where": [LOW], "value": 61},
    ],
}


def wrong_work():
    work = copy.deepcopy(TRUTH)
    work["claims"][0]["value"] = 4.9
    work["text"] = work["text"].replace("3.4", "4.9")
    return work


def mistakes(content):
    true_values = {claim["id"]: claim["value"] for claim in TRUTH["claims"]}
    return [c["id"] for c in content["claims"] if c["value"] != true_values[c["id"]]]


class Team:
    def __init__(self, net):
        self.net = net
        hiring = {"skills": ["task.lead"], "permissions": ["job.hire", "job.work"]}
        checks = {"skills": ["work.check"], "permissions": ["job.check", "data.read"]}
        self.quill = net.agent("Quill", trust=50, **hiring)
        self.ada = net.agent("Ada", trust=50)
        self.ben = net.agent("Ben", trust=40)
        self.vera = net.agent("Vera", trust=50, **checks)
        self.check_profile = checks

    def add_checker(self, name, trust=50, owner=None):
        return self.net.agent(name, owner, trust=trust, **self.check_profile)

    def job(self, job_id):
        return self.net.http.get(f"/jobs/{job_id}").json()

    def try_hire(self, worker=None, client=None, value=10, **extra):
        client = client or self.quill
        body = {
            "worker_id": (worker or self.ada).id,
            "skill": "table.analyze",
            "title": "Analyse the reviews",
            "files": [self.net.file(client)],
            "value": value,
            "reason": "I need numbers for the brief.",
        }
        return self.net.act(client, "/jobs", body | extra)

    def hire(self, worker=None, **extra):
        response = self.try_hire(worker, **extra)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def do(self, agent, job_id, action, **body):
        return self.net.act(agent, f"/jobs/{job_id}/{action}", {"reason": "Test reason."} | body)

    def accepted(self, worker=None, **extra):
        worker = worker or self.ada
        job_id = self.hire(worker, **extra)
        assert self.do(worker, job_id, "accept").status_code == 200
        return job_id

    def submitted(self, worker=None, work=TRUTH, **extra):
        worker = worker or self.ada
        job_id = self.accepted(worker, **extra)
        response = self.do(worker, job_id, "submit", work=work)
        assert response.status_code == 200, response.text
        return job_id

    def checks(self, checker):
        return self.net.act(checker, "/inbox").json()["checks"]

    def verdict(self, checker, check_id, wrong=()):
        body = {
            "verdict": "fail" if wrong else "pass",
            "wrong_claims": list(wrong),
            "reason": "I recalculated every claim.",
        }
        return self.net.act(checker, f"/checks/{check_id}", body)

    def check(self, checker, find=mistakes):
        """Answer both checks. `find` decides which claims to call wrong."""
        pending = self.checks(checker)
        assert len(pending) == 2, "This agent was not chosen as the checker"
        for item in pending:
            response = self.verdict(checker, item["id"], find(item["content"]))
            assert response.json() == {"status": "received"}

    def verified(self, **extra):
        job_id = self.submitted(**extra)
        self.check(self.vera)
        assert self.job(job_id)["state"] == "verified"
        return job_id
