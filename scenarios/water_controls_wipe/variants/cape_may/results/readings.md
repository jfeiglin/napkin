# Water service recovery after a controls outage: Cape May County, New Jersey

Water service, stored supplies and restoration work in Cape May County, New Jersey after an observed controls outage.

The people that the water systems of Cape May County, New Jersey serve, the hospitals that those systems supply and the businesses that need public water there.

Model revision `48db314bddfccd12a558af68f520e3a213172c2ef089714c5f8f7d08e085129d`. Readings are instantaneous, without reporting lags. All times are in hours.

## early

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 0 | 1 | support_exercise |
| support.filtered | 0 | 0 | 1 | support_exercise |
| support.waiting | 0 | 0 | work_h | support_exercise |
| support.completed | 0 | 0 | work_h | support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 0 | 1 | support_exercise |
| support.filtered | 2160 | 0 | 1 | support_exercise |
| support.waiting | 2160 | 0 | work_h | support_exercise |
| support.completed | 2160 | 0 | work_h | support_exercise |
| support.delivered | 2160 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |

## delayed_none

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, start_basis, priority_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 0 | 1 | support_exercise |
| support.filtered | 0 | 0 | 1 | support_exercise |
| support.waiting | 0 | 0 | work_h | support_exercise |
| support.completed | 0 | 0 | work_h | support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, start_basis, priority_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, start_basis, priority_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 0 | 1 | support_exercise |
| support.filtered | 2160 | 0 | 1 | support_exercise |
| support.waiting | 2160 | 0 | work_h | support_exercise |
| support.completed | 2160 | 0 | work_h | support_exercise |
| support.delivered | 2160 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, start_basis, priority_basis, support_exercise |

## standard

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 0 | 1 | support_exercise |
| support.filtered | 0 | 0 | 1 | support_exercise |
| support.waiting | 0 | 0 | work_h | support_exercise |
| support.completed | 0 | 0 | work_h | support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 0 | 1 | support_exercise |
| support.filtered | 2160 | 0 | 1 | support_exercise |
| support.waiting | 2160 | 0 | work_h | support_exercise |
| support.completed | 2160 | 0 | work_h | support_exercise |
| support.delivered | 2160 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, min_of_capacities, relief_by_response, start_basis, priority_basis, support_exercise |

## support_single

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0016 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## support_single_rapid

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0016 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## support_daily

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 6 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 2 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 96 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0096 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## support_daily_rapid

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 2 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 6 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 32 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0032 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## support_frequent

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 8 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 128 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0128 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## support_frequent_rapid

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 4 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 4 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 64 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0064 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## support_recovery

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 6 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 2 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 96 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0096 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## support_recovery_rapid

| Reading | Time (h) | Value | Unit | Evidence |
|---|---:|---|---|---|
| person_days_lost | 0 | 0 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 0 | 0 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 0 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 0 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 0 | 0 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 0 | 26620 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, advisory, clearance, counts_people_once |
| restored_share | 0 | 0.292961 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 0 | 0 | facility_hours | constraint_basis |
| work_remaining | 0 | 550 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 0 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 0 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 0 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 0 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 0 | 0 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 0 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 0 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 0 | 0 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| person_days_lost | 2160 | 1109.17 | person*days | service_share, population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges |
| unserved_volume | 2160 | 0.0750825 | Mgal | clearance, bulk_dependence, cape_may_bought, woodbine_bought, counts_stocks_flows, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage |
| rework_caused | 2160 | 0 | work_h | keeps_count_limited, service_incident |
| deaths | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service of a given depth and length converts into deaths. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| casualties | 2160 | Not estimated (The reviewed evidence does not establish how a loss of water service converts into serious harm. The model reports the hospitals' hours short of water instead. This outcome is not zero.) |  |  |
| economic_loss | 2160 | 3.4744e-05 | USD2025_bn | activity_transfer, economy, demand_basis, cape_may_demand, woodbine_demand, counts_stocks_flows, stored_water_bridges, cape_may_va_rate, woodbine_va_rate |
| people_interrupted_now | 2160 | 0 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once, service_share, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| people_under_advisory | 2160 | 0 | people | advisory, clearance, counts_people_once |
| restored_share | 2160 | 1 | fraction | population_basis, cape_may_homes_population, woodbine_homes_population, service_share, counts_people_once, clearance, bulk_dependence, cape_may_bought, woodbine_bought, stored_water_bridges, demand_basis, cape_may_demand, woodbine_demand, depth, room_identity, storage_hours, losses, cape_may_nameplate, woodbine_nameplate, cape_may_sold, woodbine_sold, manual, cape_may_storage, woodbine_storage, counts_stocks_flows |
| emergency_water_deficit | 2160 | 0.00110917 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |
| hospital_hours_constrained | 2160 | 0 | facility_hours | constraint_basis |
| work_remaining | 2160 | 0 | work_h | work_completion, keeps_count_limited, work, sees_controls_fail |
| people_followed | 2160 | 37650 | people | population_basis, cape_may_homes_population, woodbine_homes_population, counts_people_once |
| wider_loss | 2160 | Not estimated (Effects on other areas need a model of trade, inventories and substitution between areas that this scenario does not hold. This outcome is not zero.) |  |  |
| people_beyond_week | 2160 | Not estimated (The model follows the water that each system delivers, not each person's own days without it, so it cannot say how many people went a week or more without a break. This outcome is not zero.) |  |  |
| support.accepted | 2160 | 1 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.filtered | 2160 | 7 | 1 | service_incident, response_basis, removal_basis, support_exercise |
| support.waiting | 2160 | 0 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.completed | 2160 | 16 | work_h | service_incident, response_basis, removal_basis, support_exercise |
| support.delivered | 2160 | 0.0016 | Mgal | ration_basis, population_basis, cape_may_homes_population, woodbine_homes_population, counts_stocks_flows, counts_people_once, service_share, demand_basis, cape_may_demand, woodbine_demand, stored_water_bridges, service_incident, min_of_capacities, relief_by_response, start_basis, priority_basis, response_basis, removal_basis, support_exercise |

## Evidence

- **activity_transfer** (source_transfer). Businesses keep a share of their activity through an outage and its recovery, and the recovery lasts a multiple of the outage. A Swedish survey of stated impacts gives both for a 24-hour outage by sector, from a third of activity kept and a recovery factor of 2.7 in food production to four fifths kept and 1.1 in information services. The scenario applies sector averages chosen within that range to US areas.
- **advisory** (assumption). When the system cannot deliver its customers' normal use, the pressure falls and the system issues a boil-water advisory, as a utility did after a loss of pressure in 2026. The cause is the wiped pumps or stored water that is used up. The system sees a change of its operation and the end of its stored water at once. While its stored water is used up, it also checks its customers' service each hour, a choice for this scenario. A system that keeps its own customers in full service cuts its sales first and issues no advisory. The advisory restricts the permitted use of the water, not its physical delivery.
- **bulk_dependence** (assumption). A system that sells water to another system of the place serves its own customers first and shares what is left among its buyers in proportion to what each asks, so a buyer loses water when its seller runs short. Sales to and purchases from systems outside the place are the stated amounts of each system.
- **cape_may_bought** (source). Cape May produces all its water. NJDEP records a contract limit of 0.000 for purchased water; the only link is an emergency interconnect with Lower Township MUA, of unknown capacity.
- **cape_may_demand** (assumption). The maximum day demand is approximately 2.80 MGD and the annual average 0.95 MGD, a peak ratio of 2.9474. The 2023 sales to West Cape May, Cape May Point and Lower Township were 81.547 MGY (0.2234 MGD), 0.6585 MGD at that ratio. (2.80 - 0.6585) / 1.05 = 2.0395. The Coast Guard training center is not a separate water system, so its use stays in the demand.
- **cape_may_homes_population** (assumption). SDWIS federal data list 35,000 people served by Cape May (NJ0502001), the system's own report through its state.
- **cape_may_nameplate** (source). Total capacity of the existing plant: two reverse osmosis trains of 0.98 MGD and Well 5 at 1.00 MGD. The firm capacity, with the largest unit out of service, is 1.96 MGD (2.000 MGD for NJDEP).
- **cape_may_sold** (assumption). Sales to the three water systems outside the scenario that buy from Cape May (West Cape May, Cape May Point and Lower Township MUA): 81.547 MGY in 2023, 0.2234 MGD, times the peak ratio 2.9474 = 0.6585 MGD.
- **cape_may_storage** (source). The two tanks that the city lists: a 1 MG standpipe at the water plant and a 0.75 MG elevated tank at Columbia and Madison avenues, 1.75 MG. The same document calls the Madison Avenue tank 700,000 gallons, which would give 1.70 MG.
- **cape_may_va_rate** (assumption). 35,000 people served times the 2024 GDP per resident of its county (Cape May County, New Jersey (34009): 7,801,173 thousand dollars and 93,875 people: 83,101.71 dollars a resident) times the price factor 1.026324, over 8,760 h: 340,767.79 USD2025/h.
- **clearance** (assumption). Once its customers get their normal use again, the system samples its water and a laboratory tests it before the advisory ends, which takes a stated time. If they lose water again before the end, the system samples again later. The system sees the return of normal use at a change of its operation, and otherwise at a check each hour. A utility lifted its advisory after testing, once its service came back within hours. The boil-water notices after a hurricane and a feeder-main repair ended one to two days after sampling.
- **constraint_basis** (assumption). While reserves and deliveries do not meet the critical need, the hospitals constrain their functions in proportion to the shortfall, as a hospital that suspended new surgeries and diverted ambulances during a water loss did. The model reports the facility_hours constrained and converts them into no clinical harm.
- **counts_people_once** (identity). Each person is served by one system of the place, and the people of two systems never overlap.
- **counts_stocks_flows** (identity). Water and money move once between stocks and tallies; the flows and the sum checks create and lose nothing.
- **demand_basis** (assumption). The default daily use and plant capacity of a system, which each system of a place replaces with its own figures. The range is one that a reader can explore, from a system that only sells water to the largest metropolitan systems; it is not a measured interval.
- **depth** (assumption). With its controls wiped, a plant loses the stated share of its production and the stated share of its delivery until operators run it by hand. Production loss and pumping loss are kept apart, because stored water bridges one but not the other. The shares are choices for each kind of system.
- **economy** (assumption). The area that each system serves has a value added an hour, of which a stated share needs public water. A stated share of lost output is made up over a stated time once the water is back. A regional study estimated about 15 billion dollars of product lost in a month without water in the national capital region, and a flood study found that the duration of water loss explained business interruption; neither gives these shares, which are choices for this scenario.
- **keeps_count_limited** (identity). Work moves once from still to do to done. A crew hour is used once, on one system's work.
- **losses** (assumption). A stated share of normal use leaks from the pipes whether or not customers are served. The share is a choice for this scenario.
- **manual** (assumption). Operators switch to manual controls after a delay and keep a stated share of normal production. Two New Jersey systems switched to manual controls within an hour of losing their remote monitoring and kept service for one and a half and two and a half days; a Utah system ran by hand for about three weeks. The production that manual operation achieves is not reported, so the share is chosen for each kind of system. Running by hand never cuts the production that still runs without the controls, so a plant on manual controls produces the larger of the manual share and what the wiped controls leave.
- **min_of_capacities** (assumption). Emergency water reaches people at the smallest of four capacities, which are the approved supply, the tankers, the receiving points and the staff who hand it out. A hospital after a hurricane received about 300,000 gallons a day by tanker, and one health system deployed 28 tankers of 6,000 gallons and two 20,000 gallon pumping tankers for five hospitals. The capacities of each tier are choices for this scenario.
- **population_basis** (assumption). The default people of a system's homes, which each system of a place replaces with the people that it reports to the national inventory. Each person is served by one system only.
- **priority_basis** (assumption). Hospitals get the emergency water first, then the households, each in proportion to their need. Who comes first is a policy choice for this scenario.
- **ration_basis** (source_transfer). State planning guidance uses one gallon for each person a day as the minimum emergency drinking water allocation. The scenario applies it to each person without normal service.
- **relief_by_response** (assumption). The faster responses bring more approved water, more tankers and more staff within hours; the delayed response takes two days and brings less. Each tier is a choice for this scenario.
- **removal_basis** (assumption). After recognition, responders take a stated time to find and remove the attacker's credential and rebuild the platform's access controls. A regional system restored its SCADA in three days and kept its shared connections isolated for more than two months; a city took three weeks of manual operation.
- **response_basis** (assumption). Operators see their controls fail at once, but recognizing a cyber attack on the shared platform takes the integrator and the state's responders a stated time. One New Jersey system's vendor identified a potential cyberattack twelve hours after the alarm, and a state cyber centre arrived the next morning.
- **room_identity** (identity). Usable storage is stored water or empty room for it: water that leaves the store makes room, and water that arrives fills it.
- **sees_controls_fail** (assumption). Operators see their controls stop responding as soon as the platform runs the attacker's commands. Two New Jersey systems received alarms within minutes of losing their remote monitoring.
- **service_incident** (assumption). The initial reported outage starts the response clock. A subsequent field report specifies the observed additional repair work in work hours.
- **service_share** (assumption). The share of the system's people without their normal service equals the share of normal use that the system cannot deliver, and their time without service adds up over everyone the system serves. A pressure zone or a priority customer can differ from this average.
- **start_basis** (assumption). Deliveries start a stated time after responders recognize the attack, which is a choice for this scenario.
- **storage_hours** (source_transfer). A planning case shows that about nine tenths of nominal storage is usable once dead storage and allocations to others are excluded, and a national survey puts the storage of large systems at about 17 to 18 hours of mean production. The scenario applies the usable share to each system's reported finished-water storage.
- **stored_water_bridges** (assumption). Customers get their normal use while usable stored water remains, less the share that the wiped pumps cannot move. Once the stored water is used up, they get only what is produced, bought or received from a seller. This is a reduced form of pressure-dependent delivery; the hydraulic form needs local calibration.
- **support_exercise** (assumption). The exercise sends batches of regional casework to one emergency water support office. While cases wait, a share of the region's delivery capacity is reserved for them. The office completes requests with water from the shared supply. Containment filters subsequent notices.
- **woodbine_bought** (source). Woodbine takes all its water from its two wells; NJDEP lists no contract (purchased) water.
- **woodbine_demand** (assumption). No source reports a highest day. The 2020 yearly demand of 116.475 MGY is 0.3182 MGD; times the family median ratio 1.54385 it gives 0.4913 MGD, above the 0.457 MGD mean of the highest month (July 2020), which is a floor for the highest day. Woodbine sells no water, so 0.4913 / 1.05 = 0.4679.
- **woodbine_homes_population** (assumption). SDWIS federal data list 2,650 people served by Woodbine (NJ0516001), the system's own report through its state.
- **woodbine_nameplate** (source). NJDEP firm capacity of the two-well system, 1.080 MGD. It is the capacity with the largest unit out of service, so the full capacity is larger; no source gives it.
- **woodbine_sold** (source). No source names a buyer of Woodbine water. The NJDEP committed peak of 0.405 MGD is for approved projects not yet built.
- **woodbine_storage** (source). The borough's one water tower, 500,000 gallons (2019 master plan). No other tank is named.
- **woodbine_va_rate** (assumption). 2,650 people served times the 2024 GDP per resident of its county (Cape May County, New Jersey (34009): 7,801,173 thousand dollars and 93,875 people: 83,101.71 dollars a resident) times the price factor 1.026324, over 8,760 h: 25,800.99 USD2025/h.
- **work** (assumption). The work to recover a system's controls has three parts that different crews do, which are rebuilding and verifying the controls, reconfiguring equipment in the field and installing replacements, and each part is a stated number of standardized work hours for one system of its kind. A SCADA system was restored in three days after one incident and a city recovered for 18 months after another; measured field repairs took tens of labour hours each. The hours by skill are choices for this scenario.
- **work_completion** (identity). Work moves once from still to do to done, at the pace that the crews give it. A part of the recovery is complete when no work of it is left, and the controls are back when every part is complete.
