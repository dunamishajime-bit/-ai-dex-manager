import { orderAvailabilityLabel } from "../../lib/hp-order-availability";
import { loadHpRunnerOrderObservation } from "../../lib/server/hp-runner-order-observation";

loadHpRunnerOrderObservation().then(observation => {
  console.log(JSON.stringify({ ...observation, label: orderAvailabilityLabel(observation) }));
}).catch(() => {
  console.error("HP_ORDER_DISPLAY_OBSERVATION_FAILED");
  process.exitCode = 1;
});
