"""Search operators for the Edge-FML model using its native mixed decisions.

IMTCMO, IMTCMO-BS and DRLOS-EMCMO follow the local MATLAB baseline
operators. MOPSO-CD adapts archive-guided PSO to these decision variables.
"""
import numpy as np

from .evolution import LocalOptimizer, crowding
from .model import Solution


def improves(candidate, incumbent):
    if candidate.cv > 1e-8 or incumbent.cv > 1e-8:
        return candidate.cv < incumbent.cv
    return (np.all(candidate.objectives <= incumbent.objectives)
            and np.any(candidate.objectives < incumbent.objectives))


class MixedEvolution(LocalOptimizer):
    def differential(self, target, a, b, c, rate, guide=None):
        rng = self.rng
        if guide is None:
            values = a.resource + .5 * (b.resource - c.resource)
        else:
            values = target.resource + .5 * (guide.resource - target.resource) + .5 * (b.resource - c.resource)
            a = b = c = guide
        return Solution(
            np.where(rng.random(target.offload.size) < rate, a.offload, target.offload),
            np.where(rng.random(target.cache.size) < rate, c.cache, target.cache),
            np.where(rng.random(target.resource.size) < rate, values, target.resource),
            np.where(rng.random(target.security.size) < rate, b.security, target.security),
            target.source,
        )


class IMTCMO(MixedEvolution):
    def __init__(self, *args):
        super().__init__(*args)
        self.epsilon_start = max(s.cv for s in self.population) or 1.
        self.generation = 0

    def prepare_population(self):
        """Optional directed sampling before variation."""

    def evolve(self, generations):
        rng = self.rng
        exponent = max(1., np.log(.5 * self.epsilon_start / .5e-6) / np.log(2))
        for gen in range(1, generations + 1):
            self.generation += 1
            self.theta = self.epsilon_start * (1 - gen / generations) ** exponent
            self.prepare_population()
            leaders = sorted(self.population, key=lambda s: s.objectives[0])[:max(1, round(.2 * self.size))]
            children = []
            for i, target in enumerate(self.population):
                a, b, c = [self.population[j] for j in rng.choice(self.size, 3, replace=False)]
                if i < self.size // 2:
                    trial = self.differential(target, a, b, c, .5)
                else:
                    guide = leaders[int(rng.integers(len(leaders)))]
                    trial = self.differential(target, a, b, c, .7, guide)
                children.append(self.evaluator.repair(trial))
            self.select(self.population + children, self.theta)


class IMTCMOBS(IMTCMO):
    def prepare_population(self):
        if self.generation != 1 and self.generation % 10:
            return
        rng = self.rng
        guide = min(self.population, key=lambda s: s.objectives[0])
        diversify = rng.random() > .5
        samples = []
        for _ in range(max(10, round(.2 * self.size))):
            trial = guide.copy()
            if diversify:
                trial.offload ^= (rng.random(trial.offload.size) < .3)
                trial.cache ^= (rng.random(trial.cache.size) < .3)
                trial.security = np.clip(trial.security + np.where(
                    rng.random(trial.security.size) < .3, rng.integers(-1, 2, trial.security.size), 0), 1, 4)
                trial.resource += rng.normal(0, .2, trial.resource.size)
            else:
                trial.resource = (.5 * guide.resource + .5 * rng.random(guide.resource.size))
            samples.append(self.evaluator.repair(trial))
        self.select(self.population + samples, self.theta)


class DRLOSEMCMO(MixedEvolution):
    def __init__(self, *args):
        super().__init__(*args)
        self.exploration = .2
        self.successes = np.zeros(2)
        self.trials = np.zeros(2)

    def recombine(self, a, b, c):
        rng = self.rng
        resource = np.where(rng.random(a.resource.size) < .9, .5 * (a.resource + b.resource), c.resource)
        resource += np.where(rng.random(resource.size) < .1, rng.normal(0, .05, resource.size), 0.)
        return Solution(
            (rng.random(a.offload.size) < .5 * (a.offload + b.offload)).astype(int),
            (rng.random(a.cache.size) < .5 * (a.cache + b.cache)).astype(int),
            resource,
            rng.integers(np.minimum(a.security, b.security), np.maximum(a.security, b.security) + 1),
            a.source,
        )

    def evolve(self, generations):
        rng = self.rng
        ev = self.evaluator
        for gen in range(1, generations + 1):
            load = np.mean([np.dot(ev.tasks.cycles[ev.types], s.offload) for s in self.population])
            self.theta = 2 * (1 - np.log(gen + 1) / np.log(generations + 1)) * np.exp(
                -.8 * load / (ev.region.compute_ghz * 1e9))
            best = int(np.argmax((self.successes + 1) / (self.trials + 2)))
            children = []
            for target in self.population:
                op = int(rng.integers(2)) if rng.random() < self.exploration else best
                a, b, c = [self.population[j] for j in rng.choice(self.size, 3, replace=False)]
                trial = self.recombine(a, b, c) if op == 0 else self.differential(target, a, b, c, .35)
                child = ev.repair(trial)
                self.trials[op] += 1
                self.successes[op] += improves(child, target)
                children.append(child)
            self.select(self.population + children, self.theta)
            self.exploration = max(.05, .98 * self.exploration)


class MOPSOCD(LocalOptimizer):
    def __init__(self, *args):
        super().__init__(*args)
        self.devices = self.evaluator.region.devices
        self.tasks = len(self.evaluator.tasks)
        self.positions = np.array([self.encode(s) for s in self.population])
        self.velocity = self.rng.uniform(-.1, .1, self.positions.shape)
        self.personal_best = list(self.population)
        self.theta = 0.

    @staticmethod
    def encode(solution):
        return np.concatenate([solution.offload, solution.cache,
                               (solution.resource - .1) / .9, (solution.security - 1) / 3])

    def decode(self, position):
        offload, cache, resource, security = np.split(
            position, [self.devices, self.devices + self.tasks, self.devices + 2 * self.tasks])
        return Solution((offload >= .5).astype(int), (cache >= .5).astype(int),
                        .1 + .9 * resource, 1 + np.rint(3 * security).astype(int),
                        self.evaluator.region.region_id)

    def evolve(self, generations):
        rng = self.rng
        for _ in range(generations):
            archive = self.archive or self.population
            distances = crowding(archive, list(range(len(archive))))
            leaders = rng.integers(len(archive), size=(self.size, 2))
            guide = np.array([self.encode(archive[i if distances[i] >= distances[j] else j])
                              for i, j in leaders])
            best = np.array([self.encode(s) for s in self.personal_best])
            velocity = (.55 * self.velocity + 1.4 * rng.random(self.positions.shape) * (best - self.positions)
                        + 1.4 * rng.random(self.positions.shape) * (guide - self.positions))
            self.velocity = np.clip(velocity, -.3, .3)
            self.positions = np.clip(self.positions + self.velocity, 0, 1)
            mutation = rng.random(self.positions.shape) < 1 / self.positions.shape[1]
            self.positions[mutation] = rng.random(np.count_nonzero(mutation))
            self.population = [self.evaluator.repair(self.decode(row)) for row in self.positions]
            for i, particle in enumerate(self.population):
                previous = self.personal_best[i]
                if improves(particle, previous) or (
                        not improves(previous, particle) and rng.random() < .5):
                    self.personal_best[i] = particle
            self.update_archive()


BASELINE_OPTIMIZERS = {
    'MTDMS': LocalOptimizer,
    'IMTCMO': IMTCMO,
    'IMTCMO-BS': IMTCMOBS,
    'DRLOS-EMCMO': DRLOSEMCMO,
    'MOPSO-CD': MOPSOCD,
}
