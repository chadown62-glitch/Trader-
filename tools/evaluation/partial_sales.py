"""Independent offline differential witness for the scalar and vector calibrator."""
import json

import numpy as np

from sentinelle.dmh import memecoin_calibrator as cal, memecoin_simulator as sim


def witness():
    price = np.array([1., 1., 2., 2., 2.])
    depth = np.full(5, 1_000_000.)
    network = np.full(5, .10)
    stake = 10.
    scalar, events = cal.trade_return(price, depth, network, stake)
    data = cal.Paths(np.array([0]), np.array([0]), price[None, :], depth[None, :], network[None, :], np.ones(1))
    vector, _ = cal.replay(data, sim.CALIBRATED, size=stake)
    if [(e[0], e[1], e[2]) for e in events] != [(3, "take_profit", .2)]:
        raise ValueError("La trajectoire ne reproduit plus les mêmes ventes")
    qty = cal.entry(stake, depth[1], network[1]) / price[1]
    proceeds = [sim.value(qty * share, {"price": price[t], "liquidity_usd": depth[t]}, network[t])[0]
                for t, share in ((3, .2), (4, .8))]
    return {"evidence": "synthetic", "sale_network_cost_usd": .20, "per_fill_usd": proceeds,
            "expected_proceeds_usd": sum(proceeds), "scalar_usd": (1 + scalar) * stake,
            "vector_usd": (1 + vector[0]) * stake, "scalar_error_usd": (1 + scalar) * stake - sum(proceeds),
            "vector_error_usd": (1 + vector[0]) * stake - sum(proceeds)}


if __name__ == "__main__":
    print(json.dumps(witness(), indent=2))
