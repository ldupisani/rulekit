"""Synthetic positive and decline boundary tests for reviewed premise rules."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.document import run_document
from rulekit.kernel.engine import analyze, solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


def _matched_rules(sentence: str, reg) -> set[str]:
    doc = run_document([analyze(sentence, reg)], reg)
    return {r.match.rule.id for r in doc.rule_results[0]}


@pytest.mark.parametrize(
    "rule_id,good_sentence,bad_sentences",
    [
        (
            "arithmetic/container-three-axis-dimensions",
            "The tank is 4 meters long, 3 meters wide and 2 meters high.",
            [
                "Tank is 4 meters long, 3 meters wide and 2 meters high.",
                "The tank were 4 meters long, 3 meters wide and 2 meters high.",
            ],
        ),
        (
            "arithmetic/partial-ordinal-section",
            "The woman listens to 5 minutes of the first track of the series.",
            [
                "The woman listens to 5 minutes of first tracks of series.",
                "The woman listens to 5 minutes of the first track of series.",
                "The woman listen to 5 minutes of the first track of the series.",
            ],
        ),
        (
            "arithmetic/measured-resource-removal-length-counted-purpose",
            "The tailor uses 12 yards of ribbon for 4 dresses.",
            [
                "The tailor use 12 yards of ribbon for 4 dresses.",
                "The tailor uses 12 yards of food for 4 cakes.",
            ],
        ),
        (
            "arithmetic/budget-allocation-opening",
            "Aven has a budget of $120 per day.",
            [
                "Aven owns a budget of $120.",
                "Aven has budget of $120.",
                "Aven have a budget of $120.",
                "Dena had the budget of 12 cents per seconds.",
            ],
        ),
        (
            "arithmetic/itemized-payer-groups-with-members",
            "Three teams of 4 players each purchased the following:",
            [
                "Three teams of 4 players each purchased following:",
                "Three shops of 4 visitors each purchased the following:",
            ],
        ),
        (
            "arithmetic/collected-components-each-each",
            "Aven collected 3 cars with 4 wheels each and 2 bicycles with 2 wheels each.",
            [
                "Aven paints 3 sisters with 4 pieces each and 2 sparrows with 5 blades each.",
                "Aven collected 3 beetles with 4 wheels each and 2 crabs with 2 blades each.",
            ],
        ),
        (
            "arithmetic/shared-stock-mixed-roster",
            "The teacher shared them with her 3 friends and her sister, Aven.",
            [
                "The monkey shared them with its 3 owners and its lady, Aven.",
                "The teacher shared them with her 3 friends and her lady, Aven.",
            ],
        ),
        (
            "arithmetic/mixture-proportional-withdrawal",
            "The baker removes 4 quarts of brine from the jar.",
            [
                "The iguana removes 4 quarts of brine from the jar.",
                "The baker removes 4 quarts of brine in the jar.",
            ],
        ),
        (
            "arithmetic/budget-purpose-fraction-money",
            "Aven paid two thirds of the balance for rent.",
            [
                "Aven paid eighteen thirds of the balance for rent.",
                "Aven paid two thirds of balance for rent.",
            ],
        ),
        (
            "arithmetic/acquired-measured-resource-mass",
            "The baker brought 35 oz of buttercream.",
            [
                "The smartphone brought 35 oz of buttercream.",
            ],
        ),
        (
            "arithmetic/addressee-purchase-lots",
            "You purchased 13 cases of parcels and 14 tubs of milk.",
            [
                "You purchased 13 cases of parcel and 14 tubs of playlist.",
                "You purchased 13 cases of parcels and 14 tubs of playlist.",
            ],
        ),
        (
            "arithmetic/collected-nested-population",
            "10 boys brought 7 boxes of boots.",
            [
                "10 seagulls brings 7 pots of boot.",
                "10 boys brings 7 boxes of boots.",
                "10 boys brought 7 rolls of boots.",
            ],
        ),
        (
            "arithmetic/nested-material-container-content",
            "Every box has 2 buckets of macaroons.",
            [
                "Every roll has 2 buckets of macaroons.",
                "Every box has 2 rolls of macaroons.",
                "Every box has 2 boxes of macaroons.",
            ],
        ),
        (
            "arithmetic/measured-stock-3d",
            "A block of clay is 4 yards by 3 meters by 7 cm.",
            [
                "Block of clay is 4 yards by 3 meters by 7 cm.",
                "A block of lollipop is 4 yards by 3 meters by 7 cm.",
                "A block of clay is 4 yards by 0 meters by 7 cm.",
            ],
        ),
        (
            "arithmetic/measured-stock-3d-shared-unit",
            "A block of wood measured 15 by 14 by 19 cm.",
            [
                "Block of wood measured 15 by 14 by 19 cm.",
                "A block of yogurt measured 15 by 14 by 19 cm.",
                "A block of wood held 15 by 14 by 19 cm.",
            ],
        ),
        (
            "arithmetic/indexed-population-count",
            "Fia had 4 students in level 35.",
            [
                "Fia had 4 advertisements in level 35.",
                "Fia had 4 books in level 35.",
                "Fia had 4 advertisements in batch 35.",
            ],
        ),
        (
            "arithmetic/specification-output-context",
            "John was making markers for the team.",
            [
                "John was making marker for team.",
                "John was making markers for team.",
                "John was making marker for the team.",
            ],
        ),
        (
            "arithmetic/joint-holder-elided-count",
            "They have 35 in total.",
            [
                "They have 35 in combined.",
            ],
        ),
        (
            "arithmetic/partitioned-stock-served-to-mixed-roster",
            "Each of the pizzas was sliced into 16 pieces and the baker, her parents, and Cato each had 2 slices.",
            [
                "Each of pizzas was sliced into 16 pieces and the baker, her parents, and Cato each had 2 slices.",
                "Each of the pizzas was sliced into 16 pieces and the baker, her parents, and Cato each has 2 slices.",
            ],
        ),
        (
            "arithmetic/collection-three-shared-attributes",
            "Cards have snowflake, flower and tree patterns.",
            [
                "Cards have snowflake, snowflake and tree patterns.",
            ],
        ),
        (
            "arithmetic/nested-subset-observed-elided-count",
            "90 are both romance and mystery.",
            [
                "90 are both romance and grey.",
                "90 are both grey and romance.",
            ],
        ),
        (
            "arithmetic/affine-count-before-multiplicative-standard",
            "The baker owned 20 more apples than twice as many as the classmate.",
            [
                "The canister owned 20 more conches than twice as many as the classmate.",
                "The baker owned 20 more apples than double as many as the classmate.",
            ],
        ),
        (
            "arithmetic/itemized-marked-price-serving-total",
            "; and 3 sets of pens listed at 40 dollars in total.",
            [
                "; and 3 sets of gluten listed at 40 pounds sterling in total.",
            ],
        ),
        (
            "arithmetic/resource-fraction-spending-purpose",
            "The vet spends two eighths of them on fertilizer.",
            [
                "The vet spends two eighths of them for fertilizer.",
            ],
        ),
        (
            "arithmetic/event-multiplier-step-participle",
            "Experts predict that each following round will have thrice the number of destroyed houses as the previous one.",
            [
                "Expert predict that each following round does has thrice the amount of destroyed house as the previous 1.",
                "Experts predict that each following round will has thrice the number of destroyed houses as the previous one.",
                "Experts predict that each following round will have thrice the number of destroyed house as the previous one.",
                "Experts predict that each following round will have thrice the number of destroyed houses as the previous 1.",
            ],
        ),
        (
            "arithmetic/affine-fraction-qualified-measures",
            "Aven had 6 more than half as many red apples as green apples.",
            [
                "The whisker had 6 more than half as many red apples as green apples.",
            ],
        ),
        (
            "arithmetic/specification-ratio-counted-per",
            "The plan requires 3 pages per 2 books.",
            [
                "The recipe uses 0 suits per 9 convertibles.",
            ],
        ),
        (
            "arithmetic/additional-removal-share",
            "Another filter removes one-sixth of particles.",
            [
                "Another filter killed one-sixth of particle.",
                "Another filter killed one-sixth of particles.",
                "Another filter removes one-sixth of particle.",
            ],
        ),
        (
            "arithmetic/recipient-content-each",
            "Students receive 8 books each.",
            [
                "Jars receive 80 boats each.",
            ],
        ),
        (
            "arithmetic/budget-purpose-remainder",
            "She spent $20 on food and the rest on entertainment.",
            [
                "Rest on entertainment.",
                "and the rest on entertainment.",
            ],
        ),
        (
            "arithmetic/fraction-of-pool",
            "Fia purchased one ninth of the apples.",
            [
                "Fia purchased one ninth of the grader.",
            ],
        ),
        (
            "arithmetic/times-as-many-conjunct-elided-item",
            "The coach bought 1 ball and twice as many.",
            [
                "The coach beat 1 dough and twice as many.",
            ],
        ),
        (
            "arithmetic/paired-removal-shares",
            "1 spray kills one ninth of germs and another spray kills one-fifth of germs.",
            [
                "1 spray kills ninth of particle and another spray kill one-fifth of particle.",
                "1 spray kills one ninth of germs and another spray kill one-fifth of germs.",
                "1 spray kills one ninth of particles and another spray kills one-fifth of particles.",
            ],
        ),
        (
            "arithmetic/conditional-percent-all-units-discount-policy",
            "There was 10% discount on all shirts if you order more than 60.",
            [
                "There was seventh discount on all target if you order more than 60.",
                "There was 10% discount on all target if you order more than 60.",
                "There was 10% discount on all shirts if you order more than 0.",
            ],
        ),
        (
            "arithmetic/measured-content-causative-loss",
            "Rain causes 2 pints of oil from the tank to spill out.",
            [
                "Ml cause 9 pints of avocado from tank to spill out.",
                "Rain cause 2 pints of oil from the tank to spill out.",
                "Rain causes 2 pints of avocado from the tank to spill out.",
                "Rain causes 2 pints of oil from tank to spill out.",
                "Valve caused 4 liters of water from the tank to leak out.",
            ],
        ),
        (
            "arithmetic/affine-times-as-much-possessive-standard",
            "Aven had 17 more than double Fia's money.",
            [
                "Aven owned 17 more than double Fia's applesauce.",
            ],
        ),
        (
            "arithmetic/indexed-schedule-cancellation",
            "Heat cancelled 19 lessons on the second day.",
            [
                "Heat cancelled 19 lessons on second days.",
                "Heat cancel 19 lessons on the second day.",
            ],
        ),
        (
            "arithmetic/cash-carried-and-returned-without-pronoun",
            "The member has 30 dollars and leaves with 7 dollars.",
            [
                "The member have 30 pounds sterling and leaves with 7 dollars.",
                "The member has 30 dollars and leave with 7 dollars.",
            ],
        ),
        (
            "arithmetic/partitioned-indexed-activity",
            "The contest was divided into 17 rounds.",
            [
                "Session was shared into 17 sessions.",
                "The session was shared into 17 rounds.",
                "The session was divided into 17 sessions.",
            ],
        ),
        (
            "arithmetic/progressive-purchase-target",
            "The tailor was also purchasing woodblocks.",
            [
                "The tailor was also purchasing woodblock.",
            ],
        ),
        (
            "arithmetic/collected-components-single-each",
            "The man assembled 1 minivan with 4 wheels and 4 jets with 2 seats each.",
            [
                "The man assembled 1 minivan with 13 wings and 4 jets with 2 seats each.",
            ],
        ),
        (
            "arithmetic/resource-budget-amount-first",
            "A 90 cents budget.",
            [
                "90 cents budget.",
            ],
        ),
        (
            "arithmetic/paired-day-count",
            "On tuesday and monday, it was about 6 piñatas each day.",
            [
                "On tuesday and monday, it are about 6 piñatas each day.",
                "On monday and monday, it was about 6 piñatas each day.",
            ],
        ),
        (
            "arithmetic/per-component-resource-requirement",
            "Selene needed 2 ml of oil to repair every wheel.",
            [
                "The puppy needed 17 minutes of yogurt to repair every whisker.",
                "Selene needed 17 minutes of yogurt to repair every wheel.",
                "Selene needed 2 ml of oil to repair every whisker.",
            ],
        ),
        (
            "arithmetic/closing-account-stock-relative",
            "In all, the folder had 6 pages by the end of the current minute.",
            [
                "In all, the folder owned 6 pages by the end of current minute.",
                "In all, the folder owned 6 pages by the end of the current minute.",
                "In all, the folder had 6 pages by the end of current minute.",
            ],
        ),
        (
            "arithmetic/resumed-account-context-current-from-relative",
            "In this year at the arcade, Nora resumed working on the batch she started last minute.",
            [
                "In this year at the arcade, the dolphin resumes operating on the subdivision he begins discarding throughout next minute.",
                "In this year at the arcade, Nora resumes working on the batch she begins last minute.",
                "In this year at the arcade, Nora resumes working on the batch she started next minute.",
                "In this year at the arcade, Nora resumes working on the subdivision she started last minute.",
            ],
        ),
        (
            "arithmetic/named-indexed-activity-context",
            "Cato and Eron had a competition at the workshop.",
            [
                "Cato and Eron owned competition at workshop.",
                "Cato and Eron owned a competition at the workshop.",
                "Cato and Eron had competition at the workshop.",
                "Cato and Eron had a competition at workshop.",
            ],
        ),
        (
            "arithmetic/event-result-seed",
            "A storm caused 60 trees to collapse.",
            [
                "Storm cause 60 trees to collapse.",
                "A storm cause 60 trees to collapse.",
                "Storm caused 60 trees to collapse.",
            ],
        ),
        (
            "arithmetic/uniform-group-member-count",
            "Each team has 8 drivers.",
            [
                "Each team have 8 drivers.",
            ],
        ),
        (
            "arithmetic/group-total-of-age",
            "They have a combined age of 30.",
            [
                "Combined age of 30.",
                "They have a together age of 30.",
                "They has a combined age of 30.",
            ],
        ),
        (
            "arithmetic/activity-threshold-eligibility",
            "If the worker works more than 6 hours per shift, the worker is eligible for overtime.",
            [
                "If the school work more than 36 days per shift, the school was eligible for overtime.",
                "If the worker work more than 6 hours per shift, the worker is eligible for overtime.",
                "If the worker works more than 36 days per shift, the worker is eligible for overtime.",
                "If the worker works more than 6 hours per shift, the worker was eligible for overtime.",
            ],
        ),
        (
            "arithmetic/process-total-duration",
            "The shopkeeper finishes the project in 15 weeks.",
            [
                "The shopkeeper finishes project in 15 weeks.",
            ],
        ),
        (
            "arithmetic/two-per-member-daily-rates",
            "Every son discarded 9 hamburgers daily and every grandpa gathered 36 crabs daily.",
            [
                "Every son discarded 9 hamburgers daily and every grandpa gathered 36 bears daily.",
            ],
        ),
        (
            "arithmetic/uniform-container-stock",
            "The buyer had 4 cartons of beignets with the same amount of beignets in every carton.",
            [
                "The buyer had 1 carton of beignets with same amount of beignets in every carton.",
                "The buyer had 1 carton of beignets with the same amount of beignets in every carton.",
                "The buyer had 4 cartons of beignets with same amount of beignets in every carton.",
            ],
        ),
        (
            "arithmetic/qualified-stock-comparison-implicit",
            "John has seven halves as many regular photos.",
            [
                "John has zero halves as many regular photos.",
            ],
        ),
        (
            "arithmetic/optional-extra-pay-and-work",
            "The worker has the option of working hard to earn a bonus of an additional $18 per hour, but the effort results in a 2-hour longer workday.",
            [
                "The empire have option of working hard to earn bonus of additional $18 per second, but effort results in 40 semesters more workday.",
                "The worker have the option of working hard to earn a bonus of an additional $18 per hour, but the effort results in a 2-hour longer workday.",
                "The worker has the option of working hard to earn a bonus of an additional $18 per hour, but the effort results in a 2 hours more workday.",
            ],
        ),
        (
            "arithmetic/unqualified-subset-attribute-share",
            "One-fifth of the bagels are purple.",
            [
                "Fifth of bagels are purple.",
                "One-fifth of bagels are purple.",
            ],
        ),
        (
            "arithmetic/prefix-average-counted",
            "In the first 35 days Paige averages 80 miles.",
            [
                "In first 35 days the desktop averages 80 distances.",
                "In first 35 days Paige averages 80 miles.",
                "In the first 35 days the desktop averages 80 miles.",
                "In the first 35 days Paige averages 80 distances.",
            ],
        ),
        (
            "arithmetic/temporal-offset-times-as-old-as-future-std-now",
            "In 11 years Mary will be four times as old as her friend Eron is today.",
            [
                "In 11 months Mary will be quadruple as old as his fisherman Eron is today.",
                "In 11 months Mary will be twice as old as Eron is today.",
                "In 11 years Mary will be quadruple as old as Eron is today.",
            ],
        ),
        (
            "arithmetic/affine-frame-relation-as-standard",
            "Bira has 20 fewer than thrice the number of pouches as John.",
            [
                "Bira owns 20 fewer than thrice the quantity of pouches as John.",
            ],
        ),
        (
            "arithmetic/container-all-available-fit-observation",
            "All the plants fit.",
            [
                "All the kitchens go.",
                "All the plants go.",
                "All the kitchens fit.",
            ],
        ),
        (
            "arithmetic/goal-progress-fraction-needed",
            "Mary had three-quarters of the cash she required.",
            [
                "Mary had three-quarters the cash she requires.",
            ],
        ),
        (
            "arithmetic/threshold-share-numeric-unindexed",
            "Two-fifths of her jackets received a rating above 36.",
            [
                "Tenth of its jacket received rating above 36.",
                "Zero-fifths of her jackets received a rating above 36.",
                "Four-thirds of her jackets received a rating above 36.",
            ],
        ),
        (
            "arithmetic/joint-holder-count-total",
            "The total number of bars they have is 15.",
            [
                "The altogether number of bars they have is 15.",
            ],
        ),
        (
            "arithmetic/relative-intersection-share",
            "However, one-quarter of the particles they removed were the same ones.",
            [
                "However, one-quarter of particles they remove were the same ones.",
            ],
        ),
        (
            "arithmetic/prefix-average-fractional",
            "On the first two days Paige averages three halves of a mile.",
            [
                "On the first two days Paige averages zero halves of a mile.",
            ],
        ),
        (
            "arithmetic/fractional-fill-of-named-container",
            "The classmate filled the pool halfway and went to answer the phone.",
            [
                "The penguin filled pool halfway and went to answer phone.",
                "The classmate filled pool halfway and went to answer the phone.",
            ],
        ),
        (
            "arithmetic/contextual-spill-from-named-container",
            "While the boy's gone, my sister spills one-seventh of the juice in the tank.",
            [
                "While the boy's go, my college spills seventh of lemon in tank.",
                "While the boy's go, my sister spills one-seventh of the juice in the tank.",
            ],
        ),
        (
            "arithmetic/container-content-scale-by-number",
            "Next the roommate came back and scaled the amount of milk in the aquarium by 19.",
            [
                "Next the roommate comes back and scaled amount of pie in aquarium by 19.",
                "Next the roommate comes back and scaled the amount of milk in the aquarium by 19.",
            ],
        ),
        (
            "arithmetic/contained-mixture-relative-composition",
            "The jug had 60 liters of solution that was 19% water.",
            [
                "The jug had 60 beads of solution that was 19% water.",
                "The jug has 60 liters of solution that was 19% water.",
            ],
        ),
        (
            "arithmetic/material-stock-dimensions",
            "A sheet of paper is 7 inches by 1 inch.",
            [
                "Spool of tea is 7 inches by 1 inch.",
                "A spool of ribbon is 7 inches by 1 inch.",
                "A sheet of tea is 7 inches by 1 inch.",
            ],
        ),
        (
            "arithmetic/coordinated-measured-removals-counted",
            "2 separate rectangles measuring 16 by 5 cm and 28 by 8 yards are cut out.",
            [
                "5 separate rectangles measuring 16 by 5 cm and 28 by 8 yards are cut out.",
            ],
        ),
        (
            "arithmetic/measured-component-comparison-0-fraction",
            "To make the cake the baker needs half as many cups of flour as the number of cups of water.",
            [
                "To make curtain together with other milk the librarian need eight halves as many centimeter of gloss as number of liter of raspberry.",
                "To make the cake the baker need half as many cups of flour as the number of cups of water.",
            ],
        ),
        (
            "arithmetic/equal-resource-transfer-length",
            "The grandma sends 18 yards of ribbon evenly to 5 friends.",
            [
                "The grandma sends 18 yards of jam evenly to 5 tubs.",
                "The grandma sends 18 yards of ribbon evenly to 5 tubs.",
            ],
        ),
        (
            "arithmetic/explicit-stored-resource-loss-except-for",
            "The dog destroyed all the cash inside his wallet except for 5 cents.",
            [
                "The nail ate all balance inside its savings except for 5 cents.",
                "The dog destroyed all balance inside his savings except for 5 cents.",
            ],
        ),
        (
            "arithmetic/complementary-section-classification",
            "Two-thirds of the wagons on the bottom part of the cart were gray wagons.",
            [
                "Five thirds wagon on bottom part of cart were gray keys.",
                "Two-thirds of the wagons on the bottom part of the cart were gray keys.",
            ],
        ),
        (
            "arithmetic/budget-purpose-fraction-owned-money",
            "Eron spent three-tenths of Eron's dollars on food.",
            [
                "Eron spent thirty-six tenths of Eron's dollars on material.",
                "Eron spent zero-tenths of Eron's dollars on food.",
            ],
        ),
        (
            "arithmetic/deposit-owned-proceeds",
            "The clown deposited £13 of her profit into her bank account.",
            [
                "The clown deposited £13 of its Eron's profit into its bank account.",
                "The clown deposited £13 of her Eron's profit into her bank account.",
            ],
        ),
        (
            "arithmetic/relative-priced-pair",
            "Mary ordered a pair of socks which cost 15 pounds sterling.",
            [
                "Mary ordered pair of sock which cost 15 pounds sterling.",
            ],
        ),
        (
            "arithmetic/fronted-additional-ratio-acquisition",
            "Within 12 months, the uncle bought 70 extra boxes of books for every 10 boxes the principal bought.",
            [
                "Within 12 months, the uncle bought 70 extra vessels of word for every 10 vessels the principal bought.",
            ],
        ),
        (
            "arithmetic/named-measured-package-order",
            "Mary ordered flour, in 15-kilogram buckets, from 80 suppliers.",
            [
                "Mary ordered ribbon, in 15-kilogram bucket, from 80 suppliers.",
                "Mary ordered ribbon, in 15-kilogram buckets, from 80 suppliers.",
                "Mary ordered flour, in 15-kilogram bucket, from 80 suppliers.",
            ],
        ),
        (
            "arithmetic/pooled-stock-shared-within-group",
            "They combined all the televisions together and shared them evenly between themselves.",
            [
                "They combined all television together and share them evenly between themselves.",
                "They combined all the televisions together and share them evenly between themselves.",
            ],
        ),
        (
            "arithmetic/packaged-classified-content",
            "Each box has 6 whiteboards and one-eighth of those whiteboards are rare.",
            [
                "Each sheet owns 6 whiteboards and eighth of those whiteboards are rare.",
                "Each box owns 6 whiteboards and one-eighth of those whiteboards are rare.",
            ],
        ),
        (
            "arithmetic/attributed-remainder-contribution",
            "The muffin makes up two-fifths of the remaining weight the carpenter needs to gain.",
            [
                "The muffin makes up zero fifths of the remaining weight the carpenter needs to earn.",
                "The muffin makes up two-fifths of the remaining weight the carpenter needs to earn.",
            ],
        ),
        (
            "arithmetic/conditional-marginal-discount-policy",
            "There is a discount of four-fifths on additional books if you buy more than 1.",
            [
                "There is discount of four-fifths on additional wheat if you bought more than 1.",
                "There is a discount of four-fifths on additional books if you bought more than 1.",
            ],
        ),
        (
            "arithmetic/packaged-offer-with-stated-lot-count-progressive",
            "The supplier was offering the same box for 35 pounds sterling and it had 90 thermoses.",
            [
                "The supplier were offering equal box for 35 pounds sterling and it had 90 thermoses.",
                "The supplier offering the same box for 35 pounds sterling and it had 90 thermoses.",
                "The supplier was offering the same box for $35 and them had 90 thermoses.",
                "The supplier is offering the same box for $35 and it have 90 thermoses.",
            ],
        ),
        (
            "arithmetic/regular-price-of-offering",
            "The usual cost of a snowball was 2 dollars.",
            [
                "Usual cost of snowball was 2 dollars.",
            ],
        ),
        (
            "arithmetic/per-lot-saving",
            "A box of cereal has a £13 discount.",
            [
                "Tub of rainwater have £13 discount.",
                "A box of cereal have a £13 discount.",
            ],
        ),
        (
            "arithmetic/collected-components-each",
            "The club observes 17 subways with 50 doors each.",
            [
                "The club observe 17 seastars with 50 pieces each.",
                "The club observes 17 seastars with 50 pieces each.",
                "The club observe 17 subways with 50 doors each.",
            ],
        ),
        (
            "arithmetic/weekday-more-quantity",
            "On Saturday, the writer collected one-half more books than the daily average.",
            [
                "On saturday, the writer collected zero halves more seed than daily average.",
            ],
        ),
        (
            "arithmetic/recipient-plan-with-grouped-and-single-cohorts",
            "The salesman needs to make notebooks for 40 classes that each had 3 children and a team with 1 child.",
            [
                "The salesman need to make beetles for 40 classes that each had 3 angelfish and a team with 1 angelfish.",
                "The salesman needs to make beetles for 40 classes that each had 3 children and a team with 1 child.",
            ],
        ),
        (
            "arithmetic/event-multiplier-step-motive-participle",
            "The expert predicts that each following tornado causes double the number of collapsed trees as the previous one since each one would make the foundation less stable.",
            [
                "The expert predict that each following round causes double the number of collapsed trees as the previous one since each one would make foundation fewer stable.",
                "The expert predicts that each following round causes double the number of collapsed trees as the previous one since each one would make the foundation less stable.",
            ],
        ),
        (
            "arithmetic/collective-companions-planned",
            "A trio and 3 mothers decide to bike to the museum.",
            [
                "Trio and 3 mothers, decide to bike to desk.",
                "A trio and 3 mothers decide to bike to the desk.",
            ],
        ),
        (
            "arithmetic/conjoined-journey-durations",
            "It took Mary 40 minutes to walk to school and 7 days to ride her tractor to the office.",
            [
                "It took Mary 40 semesters to walk to school and 7 days to ride my tractor to office.",
                "It took Mary 40 minutes to walk to school and 7 days to ride her tractor to office.",
            ],
        ),
        (
            "arithmetic/per-member-fronted-period-rates",
            "Each workweek every machine produces 35 files.",
            [
                "Each workweek every plank produces 35 files.",
            ],
        ),
        (
            "arithmetic/completed-performance-with-condition-reason",
            "In February, the student did 50 situps because she felt sick.",
            [
                "On the february, the baby did 50 situps because it feel sick.",
                "On February, the student did 50 situps because she felt sick.",
                "In the February, the student did 50 situps because she felt sick.",
                "In February, the student did 50 situps because she feel sick.",
            ],
        ),
        (
            "logic-arithmetic/universal-all-have-adjustment",
            "All students have 1 more pen.",
            [
                "All nm have 1 more waitress.",
            ],
        ),
        (
            "logic-arithmetic/universal-location-exit-impossibility",
            "Nobody can leave the park.",
            [
                "Nobody can leave the bicycle.",
            ],
        ),
        # --- Batch 5 reviewed premise boundaries (44 rules) ---
        (
            "arithmetic/container-three-axis-dimensions",
            "The aquarium was 10 inches long, 4 inches wide and 40 ft tall.",
            [
                "The box was 8 metres high, 80 ft wide and 28 inches tall.",
            ],
        ),
        (
            "arithmetic/container-dimensions-relative-first-and-second",
            "The aquarium was eight ninths as long as it was high, one half as high as it was long and 40 cm wide.",
            [
                "The box was three-fourths as wide as it was wide, seventeen tenths as high as it was long, and 40 yards tall.",
            ],
        ),
        (
            "arithmetic/relative-axis-measurement",
            "The box is five ninths as long as it is wide.",
            [
                "The rooster was fourteen thirds as tall as it were long.",
                "The box was fourteen thirds as tall as it were long.",
                "The box was five ninths as wide as it was wide.",
            ],
        ),
        (
            "arithmetic/explicit-result-spill-of-possessed-content",
            "The customer dropped the box, spilling three fourths of its ethanol.",
            [
                "The period drops pool, spilling three sevenths their jam.",
                "The customer drops pool, spilling three sevenths of its jam.",
            ],
        ),
        (
            "arithmetic/ordinal-relative-material-extent",
            "The second piece is three fourths the length of the first piece.",
            [
                "The first rolls was nine fourths length of the second roll.",
                "The first roll was three fourths length of the second roll.",
            ],
        ),
        (
            "arithmetic/measured-stock-2d-shared-unit",
            "The bolt of tile measures 8 by 6 yards.",
            [
                "Rectangular the sheet of glass measured 10 by 13 mm.",
            ],
        ),
        (
            "arithmetic/measured-removal-3d",
            "The block of foam measuring 3 yards by 4 cm by 14 mm was cut out.",
            [
                "Cuboid of popcorn having 36 cm by 9 cm by 1 meter is cut out.",
                "The cuboid of popcorn measuring 36 cm by 9 cm by 1 meter is cut out.",
            ],
        ),
        (
            "arithmetic/fractional-resource-original-use",
            "Eron uses five sixths of the original cheddar cheese for bread.",
            [
                "Eron uses five sixths of the original cheddar cheese for the panel.",
            ],
        ),
        (
            "arithmetic/path-unknown-leg-word",
            "After the second turn the car drives further.",
            [
                "After the second turn the bike driving further.",
                "After the second turn the bike driven further.",
            ],
        ),
        (
            "arithmetic/path-unknown-leg-word-reference",
            "After the second turn it drives further.",
            [
                "After the first turn it driving little further.",
                "After the first turn it driven further.",
            ],
        ),
        (
            "arithmetic/anchored-relation-conjoined-measures",
            "The farm had 12 fewer caps and 11 fewer apples than the aquarium.",
            [
                "Camp arrange 15 more machines and 13 more marbles than cage.",
                "The farm delayed 12 fewer caps and 11 fewer types than the aquarium.",
            ],
        ),
        (
            "arithmetic/anchored-relation-elided",
            "The coach invited 28 fewer than the teacher.",
            [
                "The neighborhood graduated 28 less than the cupboard.",
            ],
        ),
        (
            "arithmetic/times-as-old-as-possessive-standard",
            "Bira is triple Cato's age.",
            [
                "Mary was once Mary's age.",
                "Mary is twice Mary's age.",
            ],
        ),
        (
            "arithmetic/times-as-many-elided-standard",
            "The student invited thrice as many guests.",
            [
                "The wardrobe rests quadruple as many rad.",
                "The student invited twice as many rad.",
            ],
        ),
        (
            "arithmetic/partition-membership-fraction",
            "One quarter of them are dogs.",
            [
                "Ninety ninths of them were ids.",
                "One quarter of them were rad.",
            ],
        ),
        (
            "arithmetic/uncounted-contained-population",
            "There are some exhibits in the binder.",
            [
                "There are some salmon within box.",
            ],
        ),
        (
            "arithmetic/population-membership-share",
            "Four ninths own glass beads.",
            [
                "Four ninths own glass bead.",
            ],
        ),
        (
            "arithmetic/located-share-of-present-members",
            "One quarter of the present dancers were in the university.",
            [
                "Seventy sixths of present dancer were in festival.",
                "One quarter of the present dancers were in festival.",
            ],
        ),
        (
            "arithmetic/population-rate-assessment-progressive",
            "The government is determining the average daily salary of passengers.",
            [
                "Government is determining average daily allowance of bottles.",
                "The government is determining the average daily allowance of bottles.",
            ],
        ),
        (
            "arithmetic/population-rate-assessment-finite",
            "The cowgirl determined the average daily salary of passengers.",
            [
                "Cowgirl determined average daily salary of bunches.",
                "The cowgirl determined the average daily salary of bunches.",
            ],
        ),
        (
            "arithmetic/completed-equal-value-coin-exchange",
            "The girl exchanges 20 dimes for pennies.",
            [
                "The girl exchanges 20 dimes for penny.",
            ],
        ),
        (
            "arithmetic/coin-subset-valuation",
            "Half of the dimes are iron dimes worth $70 each.",
            [
                "One-half of penny was gold nickels worth $8 each.",
                "Half of the pennies were gold nickels worth $8 each.",
            ],
        ),
        (
            "arithmetic/ordered-two-part-allocation",
            "Profit from the business was shared among 2 dancers Aven and Dena in the ratio 3: 70 respectively.",
            [
                "Profit from the transaction was shared among 2 oysters Aven and Dena in ratio 3: 70 respectively.",
                "Profit from the transaction was shared among 2 dancers Aven and Dena in ratio 3: 70 respectively.",
            ],
        ),
        (
            "arithmetic/ordered-two-part-allocation-unqualified",
            "Money was shared between 2 dancers Eron and Bira in the ratio 10: 17 respectively.",
            [
                "Money was shared between 2 crows Eron and Bira in ratio 10: 17 respectively.",
                "Money was shared between 2 dancers Eron and Bira in ratio 10: 17 respectively.",
            ],
        ),
        (
            "arithmetic/equal-account-division-among-payers",
            "The account was divided equally among principals.",
            [
                "Statement was divided evenly between all stores.",
                "The statement was divided evenly between all stores.",
            ],
        ),
        (
            "arithmetic/unit-price-with-cohort-discount",
            "The usual violin costs £60, but seniors receive a £36 discount on each violin.",
            [
                "Usual violin costs £60, but bosses receives £36 discount on each pants.",
                "The usual violin costs £60, but seniors receive a £36 discount on each pants.",
            ],
        ),
        (
            "arithmetic/purchase-by-each-person",
            "Each person bought 3 books.",
            [
                "Each person bought 0 stories.",
                "Each person bought 0 books.",
            ],
        ),
        (
            "arithmetic/relative-item-multiple",
            "The fox grows 16 trees, thrice as many roses as tulips.",
            [
                "Bill sells 60 treadmills and thrice as many beetle as jewelry.",
                "The fox grows 16 trees, thrice as many sofas as pufferfish.",
            ],
        ),
        (
            "arithmetic/located-inventory-two-subtypes-size",
            "In the playground there are 11 large balls and 60 giant balls.",
            [
                "In the playground there are 11 large videos and 60 giant videos.",
            ],
        ),
        (
            "arithmetic/complete-period-collection-deposit",
            "They add all these boxes to the tank.",
            [
                "They adds all these bean to the highway.",
                "They add all these beans to the highway.",
            ],
        ),
        (
            "arithmetic/acquired-batch-counted",
            "The boy receives 16 conches.",
            [
                "The hog receives 16 conches.",
            ],
        ),
        (
            "arithmetic/additive-purchase-target",
            "The principal also ordered books.",
            [
                "The principal also ordered the stamp.",
            ],
        ),
        (
            "arithmetic/unavailable-capacity-groups-ordinal",
            "The remaining floor is unavailable for workers.",
            [
                "Due to expense, remaining floor is unavailable for worker.",
                "Due to expense, the remaining floor is unavailable for worker.",
            ],
        ),
        (
            "arithmetic/owned-workday-return-schedule",
            "The nurse rides her tractor back and forth to the office for each of her 2 workdays.",
            [
                "The nurse rides their tractor back and forth to office for each of your 1 workday.",
                "The nurse rides her tractor back and forth to the office for each of your 2 workdays.",
            ],
        ),
        (
            "arithmetic/process-relative-part-duration",
            "It takes him thrice as long to finish the second part.",
            [
                "It take him triple as long to finish the second part.",
                "It takes him triple as long to finish the second part.",
            ],
        ),
        (
            "arithmetic/coordinated-source-relative-contribution",
            "The club gained one-half of the mass it needed from the bee over winter, and it gained twice that amount from the beef.",
            [
                "The machine received eight ninths of the mass he requires from the gum over autumn, and during autumn, he gained twice that amount from sauce.",
            ],
        ),
        (
            "arithmetic/indexed-activity-consists-of-periods",
            "The competition consisted of 9 sessions.",
            [
                "Test consisted of 9 sessions.",
            ],
        ),
        (
            "arithmetic/office-role-at-indefinite-location-in-area",
            "Fia is president at a cafe in Chicago.",
            [
                "Fia is president at a warehouse in street.",
                "Fia is president at a warehouse in the street.",
            ],
        ),
        (
            "arithmetic/nested-supply-exact-service-plan",
            "The daughter decides to bring 35 cans of pistachio, each of which contains 5 bowls of pistachio, and this will be the exact amount she needs for everyone's meal.",
            [
                "The daughter decides to bring 35 lockers of pistachio, each of which have 5 shelves of pistachio, and this will be exact amounts she required for everyone's meal.",
            ],
        ),
        (
            "arithmetic/resumed-account-context-current-from-current",
            "This hour, the uncle continued working on the batch he began discarding this second.",
            [
                "In this hour at Fia, the traveler continues working on the cart it started this day.",
            ],
        ),
        (
            "arithmetic/resumed-account-context-current-from-relative",
            "This hour, the uncle continued working on the batch he began discarding the previous hour.",
            [
                "Throughout this minute at the library, the grandkid resumed working on the jar they started cleaning over previous year.",
            ],
        ),
        (
            "arithmetic/resumed-account-context-relative-from-relative",
            "Last week, the camper continued working on the batch he began discarding the previous month.",
            [
                "Last day, the camper continued working on the batch he began discarding the previous hour.",
                "For next day at the station, the farmer resumed operating on the gym they began inspecting next month.",
            ],
        ),
        # --- Batch 6 reviewed premise boundaries (38 rules) ---
        (
            "arithmetic/times-as-old-as",
            "Aven was thrice as old as John.",
            [
                "Bira is once as old as their wife Cato.",
            ],
        ),
        (
            "arithmetic/anaphoric-multiplier-standard-as-much",
            "The student earns thrice as much.",
            [
                "Truck figure thrice as much.",
                "The truck figures thrice as much.",
            ],
        ),
        (
            "arithmetic/recipient-counted-transfer-proportional-periods",
            "The merchandiser sells balloons to 13 captains in December and then he sells half as many balloons in November.",
            [
                "The elephant sells peaches to 0 roommates in november and then she sells tenth as many peaches in september.",
                "The merchandiser sells balloons to 13 captains in December and then he sold half as many balloons in November.",
            ],
        ),
        (
            "arithmetic/ordinal-relative-material-dimension",
            "The second roll was thrice as big as the first roll.",
            [
                "And the second piece was once as big as the first piece.",
            ],
        ),
        (
            "arithmetic/unqualified-subset-attribute-share",
            "Seven tenths of the hats are green.",
            [
                "Ten tenths of the kites were black.",
            ],
        ),
        (
            "arithmetic/collection-three-nominal-attributes",
            "Some of the drawings had the bird pattern, some had the tree design and some had the animal pattern.",
            [
                "Some of the points have the snowflake pattern some have the snowflake pattern and some have the animal pattern.",
                "Some of the drawings have the snowflake pattern, some have the snowflake pattern and some have the animal pattern.",
            ],
        ),
        (
            "arithmetic/source-relative-amount",
            "The wife earned twice that amount from the fee.",
            [
                "The grandpa received twice that amount from the milkshake.",
            ],
        ),
        (
            "arithmetic/seasonal-source-inventory",
            "During autumn, the cow devoured the cheese and the tomato.",
            [
                "For autumn, the kitten received flour and the rope.",
            ],
        ),
        (
            "arithmetic/observed-remainder-contribution",
            "The grant made up one fifth of the remaining money the butcher received.",
            [
                "The cardboard makes up ten tenths of the remaining weight the captain gains.",
                "The worm made up one fifth of the remaining money the butcher receives.",
            ],
        ),
        (
            "arithmetic/per-item-class-requirement-with-counted-exception",
            "Every deck needs 7 printers except 1 deck, which needs 1.",
            [
                "Every shell required 60 steaks except 1 seashell, which required 18.",
            ],
        ),
        (
            "arithmetic/nested-unit-sales-cadence",
            "Dena sells 10 albums an hour for 4 hours a day.",
            [
                "Dena sells 10 albums a semester for 15 semesters a hour.",
                "Dena sells 10 albums a week for 4 weeks a day.",
            ],
        ),
        (
            "arithmetic/scoped-activity-rate",
            "Nora earns $12 an hour while working at her main job.",
            [
                "The tick hits 8 chocolates an minute while working the second task.",
                "Nora earns $12 an hour while working the second task.",
            ],
        ),
        (
            "arithmetic/contextual-relative-activity-rate",
            "Nora earns 25% less at her second job than at her main job.",
            [
                "The tadpole order six sevenths less in my primary station than the main projects.",
                "Nora earns 25% less at her primary station than at her main projects.",
            ],
        ),
        (
            "arithmetic/member-rated-workforce-expansion",
            "They work for 4 months and are joined by 1 bodyguard at the same rate.",
            [
                "They worked for 10 weeks and are then joined by 8 pigs at same rates.",
                "They worked for 10 weeks and are then joined by 8 workers at the same rate.",
            ],
        ),
        (
            "arithmetic/elapsed-crew-expansion",
            "Later, 19 workers join them at the same rate.",
            [
                "Later, 19 carts join they at same rate.",
                "Later, 19 workers join they at the same rate.",
            ],
        ),
        (
            "arithmetic/group-activity-duration",
            "The team shared the cabin for 7 workweeks.",
            [
                "Family cut cabin for 5 years.",
                "The family cut the cabin for 5 years.",
            ],
        ),
        (
            "arithmetic/separate-participant-schedules",
            "50 dancers play basketball on different teams.",
            [
                "50 dancers study workout for different trios.",
                "50 dancers study workout on different teams.",
            ],
        ),
        (
            "arithmetic/owned-active-period-duration",
            "Her season was 7 workweeks long.",
            [
                "My season was 50 days long.",
            ],
        ),
        (
            "arithmetic/periodic-collection-duty",
            "Every day the goalkeeper has to receive pastries from the shelf in the classroom.",
            [
                "Every day the fox has to receive pastries off the shelf on the classroom.",
                "Every day the goalkeeper has to receive pastries off the shelf in the classroom.",
            ],
        ),
        (
            "arithmetic/acquired-batch-more-discard",
            "John receives 9 more drums and discards six sevenths of those.",
            [
                "The classmate collected 13 more blankets and discard zero sevenths of those.",
                "The classmate collected 13 more blankets and discards half of those.",
            ],
        ),
        (
            "arithmetic/planned-priced-purchase-progressive",
            "The woman is planning to buy the vehicle that costs 17 pounds sterling.",
            [
                "The woman is planning to buy the vehicle that cost 17 pounds sterling.",
            ],
        ),
        (
            "arithmetic/named-equal-account-division",
            "Parents will share the tab equally amongst all households.",
            [
                "Parents do share tab equally amongst all households.",
                "Parents do share the tab equally amongst all households.",
            ],
        ),
        (
            "arithmetic/relative-measured-item-quote",
            "The teammate buys one ninth that much popcorn for $5 per cup.",
            [
                "The teammate buy ninth that much popcorn for $0 per cup.",
                "The teammate buys one ninth that much popcorn for $0 per cup.",
            ],
        ),
        (
            "arithmetic/single-product-shopping-purpose",
            "The adult went to the store to purchase a wheel.",
            [
                "The adult went to packet to purchase wheel.",
                "The adult went to the packet to purchase a wheel.",
            ],
        ),
        (
            "arithmetic/resumed-account-context-relative-from-current",
            "Last week, the camper continued working on the batch he began inspecting this month.",
            [
                "Last day, the camper continued working on the batch he began inspecting this second.",
                "For the current day, the kid continues working on the job they started consuming throughout this hour.",
            ],
        ),
        (
            "arithmetic/resource-receipt-with-work-context",
            "The customer received 6 dollars working a job.",
            [
                "The customer received 6 dollars working job.",
            ],
        ),
        (
            "arithmetic/explicit-lot-discount",
            "The bunch of carrots is sold at a discount of 35 dollars.",
            [
                "Bunch of carrot are sold at a discount of 35 dollars.",
                "The bunch of carrots are sold at a discount of 35 dollars.",
            ],
        ),
        (
            "arithmetic/material-fabrication-context",
            "The cowgirl was cutting wood.",
            [
                "The cowgirl was cutting frozen yoghurt.",
            ],
        ),
        (
            "arithmetic/fractional-content-loss-after-event",
            "One-eighth of the dough in the bucket spills after the traveler knocks the bucket over.",
            [
                "One-eighth dough in bucket spills after their crepe knock bucket over.",
                "One-eighth of the dough in the bucket spills after their crepe knocks the bucket over.",
            ],
        ),
        (
            "arithmetic/mixture-component-contained-share",
            "The gas mixture in the box contained 60% helium.",
            [
                "Gas mixture in the box contained 60% resin.",
                "The gas mixture in the box contained 60% resin.",
            ],
        ),
        (
            "arithmetic/mixture-component-content-copular-share",
            "The copper content of the bronze was 20% by mass.",
            [
                "Sunflower oil contents of bronze was 20% by count.",
                "The copper content of the bronze was 20% by count.",
            ],
        ),
        (
            "arithmetic/path-site-context",
            "The bike is driving through the tunnel with many turns.",
            [
                "The bike is drive through tunnel with many turn.",
                "The bike is drive through the tunnel with many turns.",
            ],
        ),
        (
            "arithmetic/indexed-cohort-membership",
            "The second class had 13 goalkeepers.",
            [
                "Second class had 13 goalkeepers.",
            ],
        ),
        (
            "arithmetic/indexed-group-member-measurement",
            "The first athlete was 180 cm tall.",
            [
                "First athlete was 50 cm long.",
                "The first athlete was 50 cm long.",
            ],
        ),
        (
            "arithmetic/elliptical-indexed-site-population",
            "The first had 13 houses.",
            [
                "First had 13 houses.",
            ],
        ),
        (
            "arithmetic/measured-participant-ordinal-standard",
            "The second grandpa gained 70 pounds less than the first.",
            [
                "Second grandpa gain 70 metres less than the first.",
                "The second grandpa gained 70 metres less than the first.",
            ],
        ),
        # --- Batch 7 reviewed premise boundaries (15 rules + dated-weather-input below) ---
        (
            "arithmetic/additional-initial-payment-light-verb",
            "The hunter made an additional £35 downpayment.",
            [
                "The hunter made additional £35 downpayment.",
                "The hunter made an additional £0 downpayment.",
            ],
        ),
        (
            "arithmetic/action-prefaced-measured-rate",
            "By restricting his diet the athlete loses 2 kg per week until the day of the match.",
            [
                "By restricting his method the hen increases 0 oz per week until day of the match.",
                "By restricting his diet the hen loses 2 oz per week until the day of the match.",
                "By restricting his diet the athlete increases 2 oz per week until the day of the match.",
                "By restricting his diet the athlete loses 2 oz per week until day of the match.",
                "By restricting its diet the athlete loses 2 oz per week until the day of the match.",
            ],
        ),
        (
            "arithmetic/per-item-class-requirement-with-elided-exception",
            "Each parcel needed 3 boxes except for 1 which needed 2.",
            [
                "Each text needed 36 boxes except for 1 which needed 12.",
                "Each box needed 36 boxes except for 1 which needed 12.",
            ],
        ),
        (
            "arithmetic/closing-account-progress-relative",
            "In all, the attendee collects 8 hoses by the end of next week.",
            [
                "In all, the butterfly collects 8 hoses by the end of next minute.",
                "In all, the butterfly collects 8 hoses by the end of next week.",
                "In all, the attendee collects 8 hoses by the end of next minute.",
                "In all, the attendee writes 8 suvs by the end of next week.",
            ],
        ),
        (
            "arithmetic/collected-components-single-single",
            "The boy observes 1 bicycle with 2 wheels and 1 jeep with 4 doors.",
            [
                "The bee observes 1 smartphone with 80 whiskers and 1 jeep with 15 arms.",
                "The boy observes 1 smartphone with 80 whiskers and 1 jeep with 15 arms.",
                "The bee observes 1 bicycle with 2 wheels and 1 jeep with 4 doors.",
            ],
        ),
        (
            "arithmetic/contrastive-cohort-counts-elided",
            "1 team had 7 artists and the other had 2.",
            [
                "1 couple had 7 artists and the other had 2.",
                "1 trio had 7 artists and the other had 2.",
            ],
        ),
        (
            "arithmetic/located-remainder-of-population",
            "The rest are in the amusement park.",
            [
                "Rest are in amusement park.",
                "Rest are in the amusement park.",
                "The rest are in amusement park.",
            ],
        ),
        (
            "arithmetic/acquired-measured-resource-length",
            "The child bought 6 ft of fabric to make the curtain.",
            [
                "The child started 6 ft of lip gloss to paint the curtain.",
                "The child started 6 ft of fabric to make the curtain.",
                "The child bought 6 ft of lip gloss to make the curtain.",
                "The child bought 6 ft of fabric to paint the curtain.",
            ],
        ),
        (
            "arithmetic/removed-section-fraction",
            "Two fifths of the hats on the top section of the cart are blue hats, which the salesman put back into place.",
            [
                "Seventy halves dodgeball on top sections of cart are blue hamster, which the salesman put back into place.",
                "Two halves of the hats on the top section of the cart are blue hats, which the salesman put back into place.",
                "Two fifths of the dodgeballs on the top section of the cart are blue hamsters, which the salesman put back into place.",
            ],
        ),
        (
            "arithmetic/named-joint-membership-share",
            "Four ninths of managers own the letter and the acorn.",
            [
                "Four ninths of managers own letter and acorn.",
                "Three thirds of managers own the letter and the acorn.",
            ],
        ),
        (
            "arithmetic/unoccupied-fraction-and-remainder-use",
            "One quarter of the chairs were not occupied, and the rest each had 2 guests.",
            [
                "Two halves of chairs were not occupied, and rest each have 13 netbooks.",
                "Two halves of the chairs were not occupied, and the rest each had 2 guests.",
                "One quarter of the chairs were not occupied, and the rest each have 2 guests.",
                "One quarter of the chairs were not occupied, and the rest each had 2 netbooks.",
            ],
        ),
        (
            "arithmetic/resumed-account-context-deictic-from-current",
            "Today at the museum, the attendee resumed working on the report she started this week.",
            [
                "In yesterday at the museum, the attendee resumed operating on the report she started in this second.",
                "Yesterday at the museum, the attendee resumed working on the report she started this week.",
                "Today at the museum, the attendee resumed operating on the report she started this week.",
                "Today at the museum, the attendee resumed working on the report she started in this week.",
                "Today at the museum, the attendee resumed working on the report she started this second.",
            ],
        ),
        (
            "arithmetic/measured-mixture-relative-composition",
            "The student collected 30 millilitres of oil blend which was 14% sunflower oil.",
            [
                "The goat collected 30 millilitres of oil blend in resin which was 14% sugar.",
                "The student collected 30 millilitres of oil blend in resin which was 14% sunflower oil.",
                "The student collected 30 millilitres of oil blend which was 14% sugar.",
                "The goat collected 30 millilitres of oil blend which was 14% sunflower oil.",
            ],
        ),
        (
            "arithmetic/quoted-sale-price",
            "At the market, the fisherman sold books for 11 dollars per book.",
            [
                "At closet, the fisherman sold lip gloss for 11 dollars per lip gloss.",
                "The fisherman sold lip gloss for 11 dollars per lip gloss.",
                "The fisherman sold book for 11 dollars per book.",
            ],
        ),
        (
            "arithmetic/dated-location-throughput",
            "On Sunday, 35 cars pass the mall.",
            [
                "On sunday, 35 packets travels the mall.",
                "On Sunday, 35 cars passes the mall.",
                "On Sunday, 35 cars travel the mall.",
                "On Sunday, 35 packets pass the mall.",
                "On Sunday, 35 cars pass the thermos.",
            ],
        ),
        # --- Batch 8 reviewed premise boundaries (15 rules + inactive-period-saving-plan & absent-proportion below) ---
        (
            "arithmetic/temporary-departure-for-response",
            "The housewife next went to answer the door.",
            [
                "The housewife next went to answered door.",
                "The housewife next went to answer door.",
                "The housewife next went to answered the door.",
            ],
        ),
        (
            "arithmetic/initial-stock-for-mixed-roster",
            "The coach starts with 16 rolls to share with her 2 seniors and her brother, Cato.",
            [
                "The coach start with 16 rolls to share with her 2 seniors and her brother, Cato.",
            ],
        ),
        (
            "arithmetic/resumed-account-activity-deictic",
            "The waitress continued inspecting the batch yesterday.",
            [
                "The ant continues inspecting the restaurant yesterday.",
                "The waitress continues inspecting the batch yesterday.",
                "The ant continued inspecting the batch yesterday.",
                "The waitress continued inspecting the restaurant yesterday.",
                "The waitress continues writing the collection today.",
            ],
        ),
        (
            "arithmetic/distributed-supplemental-receipt",
            "6 mums each gave John a $60 bonus because of the storm.",
            [
                "6 mums each gave John $60 bonus because of pillowcase.",
                "6 mums each gave the dog a $60 bonus.",
            ],
        ),
        (
            "arithmetic/members-in-each-cohort",
            "There are 36 grandfathers in every team.",
            [
                "There are 36 grandfathers in every duo.",
                "There are 36 grandfathers in every couple.",
            ],
        ),
        (
            "arithmetic/maximum-day-postposed-count",
            "In the week, most trains pass it on thursday - 11.",
            [
                "In the week, most sharpeners travels its on thursday - 11.",
                "In the week, most trains passes it on thursday - 11.",
                "In the week, most trains travel it on thursday - 11.",
                "In the week, most trains pass its on thursday - 11.",
            ],
        ),
        (
            "arithmetic/named-holder-ratio",
            "The ratio of pakoras that the class had compared to that which the hamster had is 8: 5.",
            [
                "The ratio of pakoras that the class had compared to that which the hamster had is 8: 0.",
                "The ratio of pakoras that the class had compared to that which the hamster had is 0: 5.",
            ],
        ),
        (
            "arithmetic/population-comparison-context",
            "17 carpenters are comparing their height based on their contract.",
            [
                "17 carpenters is comparing its height based on her contract.",
                "17 carpenters are comparing its height based on their contract.",
                "17 carpenters are comparing their height based on her contract.",
            ],
        ),
        (
            "arithmetic/nominal-change-remainder-contribution",
            "The bread makes up one-fourth of the remaining gain the husband needs to gain.",
            [
                "The grant makes up one-fourth of the remaining gain the husband had needed to gain.",
                "The bread makes up one-fourth of the remaining gain the husband had needed to gain.",
                "The grant makes up one-fourth of the remaining gain the husband needs to gain.",
                "The puppy makes up one-fourth of the remaining gain the husband needs to gain.",
            ],
        ),
        (
            "arithmetic/handled-count-event",
            "The conveyor drops 6 scrapbooks.",
            [
                "The conveyor drop 6 scrapbooks.",
            ],
        ),
        (
            "arithmetic/relative-occupation-tenure",
            "Her buyer was a waitress for 28 years more than the nurse.",
            [
                "Its buyer is a waitress for 28 years more than the company.",
                "Her buyer is a waitress for 28 years more than the nurse.",
                "Her buyer was a waitress for 28 years more than the company.",
            ],
        ),
        (
            "arithmetic/uniform-section-extent",
            "Each chapter has 6 minutes.",
            [
                "Each chapter own 6 minutes.",
                "Each chapter owns 6 minutes.",
                "Each chapter have 6 minutes.",
            ],
        ),
        (
            "arithmetic/path-gap-and-exit-word-word",
            "After the second turn the car travels a little further and at the third turn the car immediately exits the tunnel.",
            [
                "After the second turn the car drove little further and at the second turn the truck immediately exit tunnel.",
                "After the second turn the car travels a little further and at the second turn the car immediately exits the tunnel.",
                "After the second turn the car travels a little further and at the third turn the truck immediately exits the tunnel.",
                "After the second turn the car travels a little further and at the third turn the car immediately exit the tunnel.",
                "After the second turn the car travels a little further and at the third turn the car immediately exits tunnel.",
            ],
        ),
        (
            "arithmetic/basket-unit-quotes-1",
            "Mary charged 1 cent for a print.",
            [
                "Mary charged 1 cent for print.",
                "Mary charged 0 cents for a print.",
            ],
        ),
        (
            "arithmetic/partition-cardinal-proportional-delta",
            "13 of them are beige, and there are ninety thirds more of them in violet.",
            [
                "13 of them are beige, and there were ninety thirds more of them in violet.",
                "13 of them are beige, and there were 25% more of them in violet.",
            ],
        ),
        # --- Batch 9 reviewed premise boundaries (14 rules) ---
        (
            "arithmetic/nested-flavor-shares",
            "Four fifths of nuts are violet and one half of violet nuts are strawberry flavoured.",
            [
                "Four fifths of nuts are violet and two fourths of silver nuts were strawberry flavoured.",
                "Four fifths of nuts are violet and one half of silver nuts are strawberry flavoured.",
                "Four fifths of nuts are violet and one half of violet nuts were strawberry flavoured.",
            ],
        ),
        (
            "arithmetic/collected-components-single",
            "The captain collected 1 jet with 7 buttons.",
            [
                "The blue-gill collected 1 jet with 7 buttons.",
            ],
        ),
        (
            "arithmetic/adopted-resource-per-extent-specification",
            "The farmer follows the procedure of 5 grams of corn per pint of water.",
            [
                "The bee follows the procedure of 0 grams of corn per pint of bus.",
                "The farmer follows the procedure of 0 grams of corn per pint of water.",
                "The farmer follows the procedure of 5 grams of corn per pint of bus.",
            ],
        ),
        (
            "arithmetic/individual-package-contents",
            "Each bottle of jelly has 16 quarts.",
            [
                "Each bottle of jelly have 16 quarts.",
                "Each bottle of jelly has 0 quarts.",
            ],
        ),
        (
            "arithmetic/single-work-activity",
            "By washing the window.",
            [
                "By washing window.",
            ],
        ),
        (
            "arithmetic/material-denominated-quote",
            "The price of pineapple is 2 cents per pound.",
            [
                "Price of pineapple is 2 cents per foot.",
                "The price of pineapple is 2 cents per foot.",
                "Price of pineapple is 2 cents per pound.",
                "The price of fabric is 12 dollars per cup.",
            ],
        ),
        (
            "arithmetic/stated-stock-and-explicit-comparison",
            "Dena has 28 cucumbers and Bira has seven eighths as many smartphones as Aven has businesses.",
            [
                "Dena has 28 cucumbers and Bira has seven eighths as many smartphones as Aven have businesses.",
                "Dena have 28 cucumbers and Bira has seven eighths as many smartphones as Aven has businesses.",
                "Dena had 28 cucumbers and Bira has seven eighths as many smartphones as Aven has businesses.",
            ],
        ),
        (
            "arithmetic/equal-sharing-of-combined-stock",
            "They combined and shared all their helicopters evenly between themselves.",
            [
                "They combined and share all their helicopters evenly between themselves.",
                "They combines and share all their helicopters evenly between themselves.",
            ],
        ),
        (
            "arithmetic/occasion-itemized-account-population",
            "7 seniors had the tournament at the arena and ordered the following:",
            [
                "7 seniors had tournament at zoo and order the following:",
                "7 seniors had tournament at the arena and ordered the following:",
                "7 seniors had the tournament at zoo and ordered the following:",
                "7 seniors had the tournament at the arena and order the following:",
            ],
        ),
        (
            "arithmetic/promotion-ends-at-paid-sale",
            "The partner stopped after the final sale.",
            [
                "The partner stopped after final sales.",
            ],
        ),
        (
            "arithmetic/after-event-account-activity",
            "After the break, the writer writes for 11 days.",
            [
                "After the break, the frog writes for 11 days.",
                "After the break, the heater consumed for 28 weeks.",
                "After Eron, the writer writes for 11 days.",
            ],
        ),
        (
            "arithmetic/recipient-content-passive-each",
            "7 balls are assigned to every gymnast.",
            [
                "7 trains are placed to every gymnast.",
                "7 balls are placed to every gymnast.",
                "7 trains are assigned to every gymnast.",
            ],
        ),
        (
            "arithmetic/specification-ratio-counted-per-measured-output",
            "The diet needs 6 apples per 30 grams of ice cream.",
            [
                "The diet needs 60 cds per 30 grams of ice cream.",
            ],
        ),
        (
            "arithmetic/stock-for-counted-and-named-recipients",
            "The mom has 50 panels to share with her 4 kindergartners and her friend, Fia.",
            [
                "The mom owns 50 panels to share with his 4 kindergartners and his friend, Fia.",
                "The mom have 50 panels to share with her 4 kindergartners and her friend, Fia.",
                "The mom has 50 panels to share with its 4 kindergartners and her friend, Fia.",
                "The mom has 50 panels to share with her 4 kindergartners and his friend, Fia.",
            ],
        ),
        # --- Batch 10 reviewed premise boundaries (13 fixed rules) ---
        (
            "arithmetic/graded-production-input-consumption",
            "The farmer uses 18 blocks of clay for a mini animal.",
            [
                "The farmer uses 18 blocks of reese's for mini animal.",
                "The farmer uses 18 blocks of clay for mini animal.",
                "The farmer uses 18 blocks of reese's for a mini animal.",
                "The farmer use 18 blocks of clay for a mini animal.",
            ],
        ),
        (
            "arithmetic/compared-personal-task-durations",
            "Bira takes 17 minutes more than Fia to feed her dog while Dena can walk his turtle 5 minutes more quickly than Eron.",
            [
                "Bira takes 17 minutes more than Bira to feed her dog while Dena can walk his turtle 5 minutes more quickly than Eron.",
                "Bira takes 17 minutes more than Fia to feed its dog while Dena can walk his turtle 5 minutes more quickly than Eron.",
                "Bira takes 17 minutes more than Fia to feed her dog while Dena can walk his turtle 5 minutes more quickly than Dena.",
            ],
        ),
        (
            "arithmetic/event-multiplier-step",
            "Each following storm had double the number of collapsing buildings as the previous one.",
            [
                "Each following session had once the quantity of collapsing buildings as the previous one.",
                "Each following storm had once the number of collapsing buildings as the previous one.",
                "Each following storm had double the quantity of collapsing buildings as the previous one.",
            ],
        ),
        (
            "arithmetic/periodic-capability-increment",
            "Each workweek, the grandmother might read 12 more books than the workweek before.",
            [
                "Each workweek, the grandmother might read 12 more nugget than workweek before.",
                "Each workweek, the grandmother might read 12 more book than the workweek before.",
                "Each workweek, the grandmother might read 12 more nuggets than the workweek before.",
                "Each workweek, the grandmother might read 12 more books than workweek before.",
            ],
        ),
        (
            "arithmetic/gross-receipt",
            "The father received 6 pounds sterling in the lottery.",
            [
                "The father received 6 pounds sterling in lottery.",
                "The father receive 6 pounds sterling in the lottery.",
            ],
        ),
        (
            "arithmetic/located-collection-context",
            "His parent Dena went trick-or-treating in the subdivision.",
            [
                "His parent Dena went trick-or-treating in subdivision.",
                "His parent Dena go trick-or-treating in the subdivision.",
            ],
        ),
        (
            "arithmetic/holder-content-total-bare",
            "There are a total of 8 applications.",
            [
                "There are total of 8 applications.",
            ],
        ),
        (
            "arithmetic/path-immediate-exit-word-reference",
            "At the second turn it immediately exits the tunnel.",
            [
                "At the second turn it immediately exit tunnel.",
                "At the second turn it immediately exit the tunnel.",
                "At the second turn it immediately exits tunnel.",
            ],
        ),
        (
            "arithmetic/remaining-transfer-stock",
            "The wife has 35 sedans remaining.",
            [
                "The wife own 35 sedans remaining.",
                "The wife owns 35 sedans remaining.",
                "The wife have 35 sedans remaining.",
            ],
        ),
        (
            "arithmetic/additional-initial-payment-plan",
            "The administration planned to pay an extra £1 for the downpayment.",
            [
                "The administration planned to pay extra £1 for the downpayment.",
            ],
        ),
        (
            "arithmetic/named-joint-saving-share",
            "John and Fia save three fourths of their winnings for a trip.",
            [
                "John and Fia save sixteen fourths of their winnings for trip.",
                "John and Fia save sixteen fourths of their winnings for a trip.",
                "John and Fia save three fourths of their winnings for trip.",
                "John and Fia saves three fourths of their winnings for a trip.",
                "John and John save three fourths of their winnings for a trip.",
            ],
        ),
        (
            "arithmetic/budget-purpose-fraction",
            "Aven spends three tenths on rent.",
            [
                "Aven pay three tenths on rent.",
                "Aven spend three tenths on rent.",
                "Aven pays three tenths on rent.",
            ],
        ),
        (
            "arithmetic/conjoined-vehicle-journey-durations",
            "It took Bira 10 minutes to ride his wheelchair to work and 15 minutes to bike to school.",
            [
                "It took Bira 10 days to ride its wheelchair to the work and 15 minutes to bike to school.",
                "It took Bira 10 days to ride his wheelchair to the work and 15 minutes to bike to school.",
                "It took Bira 10 days to ride its wheelchair to work and 15 minutes to bike to school.",
            ],
        ),
    ],
)
def test_reviewed_premise_rules_accept_valid_and_reject_defective_surfaces(
    reg, rule_id, good_sentence, bad_sentences
):
    assert rule_id in _matched_rules(good_sentence, reg), good_sentence
    for bad in bad_sentences:
        assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)


def test_budget_allocation_proper_fraction_and_referential_money_solve(reg):
    valid = (
        "Aven has a budget of $90. "
        "Aven spent a third of the money on food and the rest on rent. "
        "How much did Aven spend on rent?"
    )
    assert solve(valid, reg).value == 60
    improper = valid.replace("a third", "four thirds")
    assert not solve(improper, reg).answer.committed
    bare_money = valid.replace("of the money", "of money")
    assert not solve(bare_money, reg).answer.committed


def test_acquired_measured_resource_emits_production_goal_only_when_stated(reg):
    from rulekit.kernel.model import BatchEvidence, RegionEvidence

    plain = run_document([analyze("The baker brought 35 oz of buttercream.", reg)], reg)
    plain_facts = [f for r in plain.rule_results[0] for f in r.facts]
    assert any(isinstance(f, RegionEvidence) for f in plain_facts)
    assert not any(
        isinstance(f, BatchEvidence) and f.kind == "resource-production-goal"
        for f in plain_facts
    )

    with_goal = run_document(
        [analyze("The baker bought 35 oz of clay to make models.", reg)], reg
    )
    goal_facts = [f for r in with_goal.rule_results[0] for f in r.facts]
    assert any(isinstance(f, RegionEvidence) for f in goal_facts)
    assert any(
        isinstance(f, BatchEvidence)
        and f.kind == "resource-production-goal"
        and f.container == "model"
        for f in goal_facts
    )


def test_marginal_unit_attribute_does_not_pollute_generic_qualified_nouns(reg):
    assert not reg.attribute_applies_to("additional", "apple")
    assert not reg.attribute_applies_to("additional", "onion")


def test_gathered_emits_lemmatized_verb_in_daily_rate(reg):
    from rulekit.kernel.model import Rate

    doc = run_document(
        [
            analyze(
                "Every son discarded 9 hamburgers daily and every grandpa gathered 36 crabs daily.",
                reg,
            )
        ],
        reg,
    )
    rates = [
        f
        for r in doc.rule_results[0]
        if r.match.rule.id == "arithmetic/two-per-member-daily-rates"
        for f in r.facts
        if isinstance(f, Rate)
    ]
    assert [rate.verb for rate in rates] == ["discard", "gather"]


def test_contextual_batch4_premise_boundaries(reg):
    from rulekit.generation import generate_candidate

    project = load_project(Path("projects/curated"))

    # group-total-of-age: discharges 'They' refers obligation and uses year-unit context
    age_cand = generate_candidate(project, rule_id="arithmetic/group-total-of-age", seed=51007)
    assert age_cand.target_status == "matched"
    assert not age_cand.deficiencies
    assert any("year" in s for s in age_cand.context_before)

    # measured-content-add-quantity: rejects non-intentional 'conch' in measured-content-resulting-total
    assert "arithmetic/measured-content-resulting-total" in _matched_rules(
        "The doctor put enough oregano into the bucket to bring the weight to 50 grams.", reg
    )
    assert "arithmetic/measured-content-resulting-total" not in _matched_rules(
        "The conch put enough oregano into the bucket to bring the weight to 50 grams.", reg
    )

    # joint-holder-elided-count: contextual generation emits preceding ratio context
    joint_cand = generate_candidate(project, rule_id="arithmetic/joint-holder-elided-count", seed=1)
    assert joint_cand.target_status == "matched"
    assert joint_cand.context_before

    # container-totality-transfer: context_before restricts context_item to transferable_quantity_object
    tot_cand = generate_candidate(project, rule_id="arithmetic/container-totality-transfer", seed=1)
    assert tot_cand.target_status == "matched"
    assert tot_cand.context_before
    assert not reg.word_in_category("tutorial", "transferable_quantity_object")


def test_contextual_batch5_premise_boundaries(reg):
    from rulekit.generation import generate_candidate

    project = load_project(Path("projects/curated"))

    # group-total-leading-existential: discharges existential verb subject obligation
    res = solve("In total there were 18 instruments.", reg)
    assert "arithmetic/group-total-leading-existential" in {
        r.match.rule.id for r in res.document.rule_results[0]
    }
    assert not res.deficiencies()

    # Contextual rules from Batch 5 must generate strict candidates cleanly with
    # zero deficiencies and tense-aligned contexts.
    for rule_id in (
        "arithmetic/measured-content-add-quantity",
        "arithmetic/fractional-resource-original-use",
        "arithmetic/partition-membership-fraction",
        "arithmetic/process-relative-part-duration",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)


        assert cand.context_before, (rule_id, cand.sentence)

    # Standalone Batch 5 rules that previously failed strict generation or context checks.
    for rule_id in (
        "arithmetic/additive-purchase-target",
        "arithmetic/resumed-account-context-current-from-current",
        "arithmetic/resumed-account-context-current-from-relative",
        "arithmetic/resumed-account-context-relative-from-relative",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)




def test_contextual_batch6_premise_boundaries(reg):
    from rulekit.generation import generate_candidate

    project = load_project(Path("projects/curated"))

    # elliptical-indexed-site-population: discharges verb subject obligation with zero deficiencies
    res = solve("The first had 13 houses.", reg)
    assert "arithmetic/elliptical-indexed-site-population" in {
        r.match.rule.id for r in res.document.rule_results[0]
    }
    assert not res.deficiencies()

    # Contextual rules from Batch 6 must generate strict candidates cleanly with
    # zero deficiencies and aligned contexts.
    for rule_id in (
        "arithmetic/source-relative-amount",
        "arithmetic/owned-active-period-duration",
        "arithmetic/periodic-resource-successive-gain",
        "arithmetic/coordinated-stored-resource-loss-except-for",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)


        assert cand.context_before, (rule_id, cand.sentence)


def test_batch7_dated_weather_expletive_it_and_strict_roundtrips(reg):
    from rulekit.generation import generate_candidate

    project = load_project(Path("projects/curated"))

    # dated-weather-input discharges expletive 'it' refers obligation with zero deficiencies
    res = solve("On Tuesday it rained 30 inches.", reg)
    assert "arithmetic/dated-weather-input" in {
        r.match.rule.id for r in res.document.rule_results[0]
    }
    assert not res.deficiencies()
    assert "arithmetic/dated-weather-input" not in _matched_rules(
        "On Tuesday it rained 30 pounds.", reg
    )

    # quoted-sale-price only binds site on referential retail/venue nouns
    for bad_site_sent in (
        "At the closet, the fisherman sold books for 11 dollars per book.",
        "At market, the fisherman sold books for 11 dollars per book.",
    ):
        doc = run_document([analyze(bad_site_sent, reg)], reg)
        q_matches = [
            r.match for r in doc.rule_results[0] if r.match.rule.id == "arithmetic/quoted-sale-price"
        ]
        assert all("site" not in m.slots for m in q_matches), bad_site_sent

    # All 16 Batch 7 rules generate strict candidates cleanly with zero deficiencies.
    for rule_id in (
        "arithmetic/additional-initial-payment-light-verb",
        "arithmetic/action-prefaced-measured-rate",
        "arithmetic/per-item-class-requirement-with-elided-exception",
        "arithmetic/dated-weather-input",
        "arithmetic/closing-account-progress-relative",
        "arithmetic/collected-components-single-single",
        "arithmetic/contrastive-cohort-counts-elided",
        "arithmetic/located-remainder-of-population",
        "arithmetic/acquired-measured-resource-length",
        "arithmetic/removed-section-fraction",
        "arithmetic/named-joint-membership-share",
        "arithmetic/unoccupied-fraction-and-remainder-use",
        "arithmetic/resumed-account-context-deictic-from-current",
        "arithmetic/measured-mixture-relative-composition",
        "arithmetic/quoted-sale-price",
        "arithmetic/dated-location-throughput",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)




def test_batch8_saving_plan_obligations_and_strict_roundtrips(reg):
    from rulekit.generation import generate_candidate

    project = load_project(Path("projects/curated"))

    # inactive-period-saving-plan discharges 'he' refers and infinitival 'to' object with bare 'days' allowed
    res = solve("The dad intends to use days he's not playing tennis to save up.", reg)
    assert "arithmetic/inactive-period-saving-plan" in {
        r.match.rule.id for r in res.document.rule_results[0]
    }
    assert not res.deficiencies()

    # absent-proportion rejects improper/whole fractions and generates explicit unit fractions
    assert "arithmetic/absent-proportion" in _matched_rules(
        "One fifth of passengers were absent.", reg
    )
    assert "arithmetic/absent-proportion" not in _matched_rules(
        "Two halves of passengers were absent.", reg
    )

    # distributed-supplemental-receipt only binds optional reason on non-inventory referential nouns
    for bad_reason_sent in (
        "6 mums each gave John a $60 bonus because of pillowcase.",
        "6 mums each gave John a $60 bonus because of the pillowcase.",
    ):
        doc = run_document([analyze(bad_reason_sent, reg)], reg)
        d_matches = [
            r.match
            for r in doc.rule_results[0]
            if r.match.rule.id == "arithmetic/distributed-supplemental-receipt"
        ]
        assert all("reason" not in m.slots for m in d_matches), bad_reason_sent

    # All 17 Batch 8 rules generate strict candidates cleanly with zero deficiencies.
    for rule_id in (
        "arithmetic/temporary-departure-for-response",
        "arithmetic/initial-stock-for-mixed-roster",
        "arithmetic/resumed-account-activity-deictic",
        "arithmetic/distributed-supplemental-receipt",
        "arithmetic/members-in-each-cohort",
        "arithmetic/maximum-day-postposed-count",
        "arithmetic/named-holder-ratio",
        "arithmetic/population-comparison-context",
        "arithmetic/absent-proportion",
        "arithmetic/inactive-period-saving-plan",
        "arithmetic/nominal-change-remainder-contribution",
        "arithmetic/handled-count-event",
        "arithmetic/relative-occupation-tenure",
        "arithmetic/uniform-section-extent",
        "arithmetic/path-gap-and-exit-word-word",
        "arithmetic/basket-unit-quotes-1",
        "arithmetic/partition-cardinal-proportional-delta",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)




@pytest.fixture
def isolated_workbench(monkeypatch, tmp_path):
    """Strict probes must not record attempts in the user's Designer ledger."""
    from rulekit.generation import exploration
    from rulekit.generation.workbench import GenerationWorkbench

    monkeypatch.setattr(exploration, "exploration_path", lambda project: tmp_path / "attempts.jsonl")
    monkeypatch.setattr(exploration, "exploration_failure_path", lambda project: tmp_path / "failures.jsonl")
    return GenerationWorkbench(Path("projects/curated"))


def test_batch9_strict_roundtrips_and_workbench_probe_reachability(reg, isolated_workbench):
    from rulekit.generation import generate_candidate

    project = load_project(Path("projects/curated"))
    wb = isolated_workbench

    rules_by_id = {r.id: r for r in reg.rules}
    assert rules_by_id["arithmetic/group-total-trailing"].generation == "contextual"
    assert rules_by_id["arithmetic/single-work-activity"].generation == "contextual"
    assert rules_by_id["arithmetic/named-installment-duration"].generation == "contextual"

    # single-work-activity discharges its gerund verb subject obligation cleanly.
    res = solve("By washing the window.", reg)
    assert "arithmetic/single-work-activity" in {
        r.match.rule.id for r in res.document.rule_results[0]
    }
    assert not res.deficiencies()

    # The elliptical total now has a comparison supplying both members.
    for rule_id in (
        "arithmetic/group-total-trailing",
        "arithmetic/nested-flavor-shares",
        "arithmetic/collected-components-single",
        "arithmetic/adopted-resource-per-extent-specification",
        "arithmetic/individual-package-contents",
        "arithmetic/material-denominated-quote",
        "arithmetic/stated-stock-and-explicit-comparison",
        "arithmetic/collection-four-shared-attributes",
        "arithmetic/equal-sharing-of-combined-stock",
        "arithmetic/occasion-itemized-account-population",
        "arithmetic/promotion-ends-at-paid-sale",
        "arithmetic/after-event-account-activity",
        "arithmetic/recipient-content-passive-each",
        "arithmetic/specification-ratio-counted-per-measured-output",
        "arithmetic/stock-for-counted-and-named-recipients",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)



    # Probe catalog filters unreachable bare referential surfaces and role-incompatible fillers
    # so previously failing GenerationError rules generate cleanly through the workbench.
    for rule_id in (
        "arithmetic/periodic-measured-increase",
        "arithmetic/container-content-scale-by-fraction",
        "arithmetic/return-journey-schedule",
        "arithmetic/named-encounter",
        "arithmetic/resumed-account-work-relative",
        "arithmetic/bounded-completed-service",
    ):
        cand = wb.generate_candidate(rule_id=rule_id, seed=101, generation_mode="strict")
        assert cand["target_status"] == "matched", (rule_id, cand["sentence"])
        assert not cand["deficiencies"], (rule_id, cand["deficiencies"], cand["sentence"])


def test_batch10_fixed_rules_generate_cleanly() -> None:
    from rulekit.generation.sample import generate_candidate

    project = load_project(Path("projects/curated"))
    for rule_id in (
        "arithmetic/graded-production-input-consumption",
        "arithmetic/compared-personal-task-durations",
        "arithmetic/event-multiplier-step",
        "arithmetic/periodic-capability-increment",
        "arithmetic/gross-receipt",
        "arithmetic/located-collection-context",
        "arithmetic/holder-content-total-bare",
        "arithmetic/path-immediate-exit-word-reference",
        "arithmetic/remaining-transfer-stock",
        "arithmetic/additional-initial-payment-plan",
        "arithmetic/named-joint-saving-share",
        "arithmetic/budget-purpose-fraction",
        "arithmetic/conjoined-vehicle-journey-durations",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=101, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)


def test_batch11_fixed_rules_boundaries_and_generation(reg) -> None:
    from rulekit.generation.sample import generate_candidate

    cases = [
        (
            "arithmetic/continued-relative-item-difference",
            "The tractor produced 30 fewer handlebars.",
            [
                "The tractor produced 30 fewer handlebar.",
                "The tractor produced 1 more sweets.",
            ],
        ),
        (
            "arithmetic/fraction-of-owned-holding-spent",
            "The mother uses seven ninths of her fertilizers for the paintbrush.",
            [
                "The mother uses seven ninths of my Aven's fertilizers for the paintbrush.",
            ],
        ),
        (
            "arithmetic/anchored-relation",
            "Eron added 40 fewer fights than Bira did.",
            [
                "Eron added 40 less fights than Bira does.",
                "Eron added 40 fewer fights than Bira does.",
                "Eron adds 40 fewer fights than Bira did.",
            ],
        ),
        (
            "arithmetic/relative-holder-capacity",
            "The first tub is twice the size of the second tub.",
            [
                "The tower are triple the size of the sidewalk.",
                "The tower is once the size of the sidewalk.",
                "The tower is triple the size of the tower.",
                "The first tub is twice the size of the first tub.",
            ],
        ),
        (
            "arithmetic/nested-content-remainder",
            "The remaining folders have 50 cartons with each carton having 14 notebooks.",
            [
                "Remaining folder have 50 cartons with a carton having 14 notebooks.",
                "The remaining folder have 50 cartons with each carton having 14 notebooks.",
                "The remaining folders have 50 cartons with a carton having 14 notebooks.",
            ],
        ),
        (
            "arithmetic/postpositive-unit-price",
            "Bracelets cost 14 pounds sterling each.",
            [
                "Bracelet costs 14 pounds sterling each.",
                "Bracelets costs 14 pounds sterling each.",
            ],
        ),
        (
            "arithmetic/periodic-measured-increase",
            "The tree grew at a rate of 20 inches every second.",
            [
                "The tree grew at rate of 20 inches every second.",
            ],
        ),
        (
            "arithmetic/machine-batch-capacity",
            "The washer can hold 7 towels per batch.",
            [
                "Washer can hold 7 towels per batch.",
            ],
        ),
        (
            "arithmetic/reduced-personal-task-duration",
            "Cato can clean his dolphin 9 minutes more quickly than Fia.",
            [
                "Cato can clean its dolphin 9 minutes more quickly than Fia.",
            ],
        ),
    ]
    for rule_id, good, bads in cases:
        assert rule_id in _matched_rules(good, reg), (rule_id, good)
        for bad in bads:
            assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)

    # group-total-sum-of-age discharges 'their' refers obligation cleanly
    age_res = solve("Aven is 8 years older than Cato. The sum of their ages is 70.", reg)
    assert not age_res.document.gaps

    project = load_project(Path("projects/curated"))
    for rule_id in (
        "arithmetic/continued-relative-item-difference",
        "arithmetic/fraction-of-owned-holding-spent",
        "arithmetic/anchored-relation",
        "arithmetic/relative-holder-capacity",
        "arithmetic/nested-content-remainder",
        "arithmetic/group-total-sum-of-age",
        "arithmetic/postpositive-unit-price",
        "arithmetic/periodic-measured-increase",
        "arithmetic/machine-batch-capacity",
        "arithmetic/reduced-personal-task-duration",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=111, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)


def test_batch12_fixed_rules_boundaries_and_generation(reg, isolated_workbench) -> None:
    from rulekit.generation.sample import generate_candidate

    cases = [
        (
            "arithmetic/counterpart-cohort-membership",
            "The other crowd had 1 bodyguard.",
            ["Other crowd had 1 bodyguard."],
        ),
        (
            "arithmetic/group-total-of",
            "A total of 10 limbs.",
            ["Total of 10 limbs."],
        ),
        (
            "arithmetic/closing-account-progress-past-relative",
            "In all, the captain sorted 17 cartridges by the end of last week.",
            ["In all, the captain sorts 17 cartridges by the end of last week."],
        ),
        (
            "arithmetic/event-entry-screening",
            "The senior is checking id to get into the movie.",
            [
                "The senior is checking id to gets into the movie.",
                "The senior is checking id to get into movie.",
            ],
        ),
        (
            "arithmetic/return-journey-schedule",
            "The baker bikes to and from school twice a semester.",
            ["The baker bikes to and from school quadruple a semester."],
        ),
        (
            "arithmetic/all-savings-priced-intention",
            "The seller saved all her cash because she hoped to buy a frame for 17 pounds sterling.",
            ["The seller saved all her cash because she hoped to buy frame for 17 pounds sterling."],
        ),
        (
            "arithmetic/group-purchase-priced-item",
            "19 teachers bought 50 footballs that cost 12 pounds sterling each.",
            ["19 teachers bought 50 footballs that costs 12 pounds sterling each."],
        ),
        (
            "arithmetic/deposit-owned-proceeds",
            "The company deposits 50 pounds sterling from its profit into its account.",
            [
                "The company deposit 50 pounds sterling from its profit into its account.",
                "The company deposits 50 pounds sterling from his profit into his account.",
            ],
        ),
        (
            "arithmetic/measured-packaged-purchase",
            "The guardian buys 70 cartons of flour that are 17 oz each.",
            [
                "The guardian buy 70 cartons of flour that are 17 oz each.",
                "The guardian buys 70 cartons of pancake that are 17 oz each.",
                "The guardian buys 1 carton of flour that is 17 oz each.",
            ],
        ),
        (
            "arithmetic/three-work-activities",
            "By raking, mowing and shovelling the driveway.",
            [],
        ),
    ]
    for rule_id, good, bads in cases:
        assert rule_id in _matched_rules(good, reg), (rule_id, good)
        for bad in bads:
            assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)

    project = load_project(Path("projects/curated"))
    for rule_id in (
        "arithmetic/counterpart-cohort-membership",
        "arithmetic/group-total-of",
        "arithmetic/closing-account-progress-relative",
        "arithmetic/closing-account-progress-past-relative",
        "arithmetic/event-entry-screening",
        "arithmetic/return-journey-schedule",
        "arithmetic/all-savings-priced-intention",
        "arithmetic/group-purchase-priced-item",
        "arithmetic/deposit-owned-proceeds",
        "arithmetic/measured-packaged-purchase",
        "arithmetic/three-work-activities",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=122, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)

    # Workbench exploration probe filtering respects partitive_compatible

    wb = isolated_workbench
    wb_cand = wb.generate_candidate(
        rule_id="arithmetic/measured-packaged-purchase",
        seed=77712,
        generation_mode="strict",
    )
    assert wb_cand["target_status"] == "matched", wb_cand["sentence"]
    assert not wb_cand["deficiencies"], (wb_cand["deficiencies"], wb_cand["sentence"])


def test_batch13_fixed_rules_boundaries_and_generation(reg) -> None:
    from rulekit.generation.sample import generate_candidate
    from rulekit.generation.workbench import GenerationWorkbench

    cases = [
        (
            "arithmetic/mixture-counted-sample",
            "The alloy had 18 beads.",
            ["Alloy had 18 beads."],
        ),
        (
            "arithmetic/supplement-for-counted-services",
            "For 15 gates the student got an additional £35 tip each.",
            ["For 15 gates the student got additional £35 tip each."],
        ),
        (
            "arithmetic/equal-resource-transfer-mass",
            "The grandkid poured 3 pounds of flour equally amongst 8 packs.",
            [
                "The grandkid poured 3 pounds of olive equally amongst 8 packs.",
                "The grandkid poured 3 pounds of clay equally amongst 8 packs.",
            ],
        ),
        (
            "arithmetic/personal-task-duration",
            "Aven can clean his alligator in 28 months.",
            [
                "Aven can play his alligator in 28 months.",
                "Aven can walk his bedroom in 28 months.",
            ],
        ),
        (
            "arithmetic/measured-content-pour",
            "The baker poured 7 quarts of frosting into the box.",
            [
                "The couch poured 7 quarts of frosting into the box.",
                "The baker pour 7 quarts of frosting into the box.",
            ],
        ),
        (
            "arithmetic/after-event-account-activity",
            "After the break, the teachers type for 9 minutes.",
            [
                "After the break, the sea star produced for 15 minutes more.",
            ],
        ),
        (
            "arithmetic/coordinated-qualified-relative-stock-named-fraction",
            "The clerk has fourteen ninths as many normal forks as the client has and one eighth the quantity of usual forks.",
            [
                "The clerk has fourteen ninths as many normal forks as the client has and eighth the quantity of usual forks.",
            ],
        ),
        (
            "arithmetic/affine-times-as-much-possessive-standard",
            "Cato has 14 more than twice Mary's money.",
            [
                "Cato has 14 more than twice Mary's music.",
            ],
        ),
        (
            "arithmetic/boundary-source-inventory",
            "At the end of autumn, the chicken eats the jelly bean and the burger.",
            [
                "At end of autumn, the chicken eats the jelly bean and the burger.",
            ],
        ),
    ]
    for rule_id, good, bads in cases:
        assert rule_id in _matched_rules(good, reg), (rule_id, good)
        for bad in bads:
            assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)

    # Explicit unit fraction also admits article-preceded unit fractions and bare 'half'
    assert "arithmetic/coordinated-qualified-relative-stock-named-fraction" in _matched_rules(
        "The clerk has half as many normal forks as the client has and an eighth the quantity of usual forks.",
        reg,
    )

    project = load_project(Path("projects/curated"))
    for rule_id in (
        "arithmetic/mixture-counted-sample",
        "arithmetic/supplement-for-counted-services",
        "arithmetic/equal-resource-transfer-mass",
        "arithmetic/personal-task-duration",
        "arithmetic/measured-content-pour",
        "arithmetic/after-event-account-activity",
        "arithmetic/coordinated-qualified-relative-stock-named-fraction",
        "arithmetic/affine-times-as-much-possessive-standard",
        "arithmetic/boundary-source-inventory",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=133, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)

    # Exploration probe filtering handles number_compatible, bound_requires_category, and same_lemma
    from rulekit.generation.exploration import choose_exploration_target

    for skipped_rule in ("arithmetic/fraction-of-pronoun", "arithmetic/affine-frame-relation"):
        sel = choose_exploration_target(
            project,
            rule_id=skipped_rule,
            seed=130820265,
            objective="least_attempted_rule",
        )
        wb_cand = generate_candidate(
            project,
            rule_id=sel.rule_id,
            seed=130820265,
            locked_bindings=sel.locked_bindings,
            generation_mode="strict",
        )
        assert wb_cand.target_status in {"matched", "shadowed"}, (skipped_rule, wb_cand.sentence)


def test_batch14_fixed_rules_boundaries_and_generation(reg) -> None:
    from rulekit.generation.fillers import _Filler, _expected_indefinite_article
    from rulekit.generation.sample import generate_candidate

    cases = [
        (
            "arithmetic/joint-saving-policy",
            "They decided to work as spectators and save four tenths of what they make for their holiday.",
            ["They decided to work as spectator and save four tenths of what they make for their holiday."],
        ),
        (
            "arithmetic/preparation-with-contribution-target",
            "The bear is preparing to compete for summer and needs to gain 3 cents.",
            [
                "The mower is preparing to compete for summer and needs to gain 3 cents.",
                "The bear is preparing to compete for summer and needed to gain 3 cents.",
            ],
        ),
        (
            "arithmetic/measured-cohort-discount",
            "Siblings at or under 5 feet tall receive a £13 discount on each spoon.",
            [
                "Siblings at or under 0 mm long receive an £13 discount on each spoon.",
                "Siblings at or under 5 feet long receive a £13 discount on each spoon.",
            ],
        ),
        (
            "arithmetic/threshold-share-numeric",
            "Half of level 16 films get the rating over 7.",
            ["Half of level 16 film get the rating over 7."],
        ),
        (
            "arithmetic/measured-length-removal-with-purpose",
            "The buyer uses 3 inches of cheese for the assignment.",
            ["The buyer uses 3 inches of cheese for assignment."],
        ),
        (
            "arithmetic/mixture-component-content-of-share",
            "The bead mixture has a helium content of 60%.",
            ["Bead mixture has helium content of 60%."],
        ),
        (
            "arithmetic/inactive-period-saving-plan-explicit-copula",
            "The pal wants to use workweeks she is not playing baseball to save.",
            ["The pal wants to use workweeks she is not playing yoga to save."],
        ),
        (
            "arithmetic/coordinated-source-relative-contribution",
            "The mother gains two ninths of the money she requires from cloth in spring, and she gains double that amount from the soda.",
            ["The mother gains two ninths of the money he requires from cloth in spring, and he gains double that amount from the soda."],
        ),
        (
            "arithmetic/supplement-per-completed-service",
            "For every window the hen got a $10 gratuity.",
            ["For every window the hen got 10 cents gratuity."],
        ),
        (
            "arithmetic/periodic-rate-every-span",
            "The baker completes 9 fans every 60 minutes.",
            ["The bucket completes 9 fans every 60 minutes."],
        ),
        (
            "arithmetic/group-entry-rejections-single",
            "The employee denies two ninths of 18 ladies from Fia.",
            [
                "The employee deny two ninths of 18 ladies from Fia.",
                "The employee denies two ninths of 0 ladies from Fia.",
            ],
        ),
        (
            "arithmetic/sequential-percent-remainder-partition",
            "In a university with 24 students, one sixth enrolled in business courses, three-fourths of the remaining enrolled in humanities courses, and the rest enrolled in science courses.",
            ["In a university with 24 students one sixth enrolled in business courses three-fourths of the remaining enrolled in humanities courses and the rest enroll in science courses."],
        ),
        (
            "arithmetic/resulting-measured-rate-until-event",
            "The grandfather is on a formula that results in him losing 4 kilograms per semester until the game.",
            [
                "The grandfather am on formula that result in him losing 4 kilograms per semester until the game.",
                "The grandfather is on a formula that result in him losing 4 kilograms per semester until the game.",
            ],
        ),
        (
            "arithmetic/inventory-subtype-withdrawal-and-proportion",
            "The mason removes 19 violet potatoes and twice as many black-and-white potatoes as the quantity of grey potatoes that he removes.",
            ["And the mason removes 19 violet potatoes and quadruple as many black-and-white potatoes as quantity of grey potatoes that he removes."],
        ),
        (
            "arithmetic/resumed-account-context-relative-from-relative",
            "Last minute at the apartment, the guest continued working on the task she began inspecting last week.",
            ["Last minute at the apartment, the guest continued working on the task she began inspecting in last week."],
        ),
        (
            "arithmetic/budget-purpose-fraction-owned-money",
            "Dena spent one seventh of Dena's money on clothing.",
            [
                "Dena pay one seventh of Dena's pounds on clothing.",
                "Dena paid one seventh of Dena's pounds on clothing.",
            ],
        ),
        (
            "arithmetic/owned-area-anchor",
            "Bira's plot is 2 square millimeters.",
            ["Bira's plot is 2 square millimeter."],
        ),
        (
            "arithmetic/individual-companions",
            "The shopper and 1 person ran to the backyard.",
            ["Shopper and 1 person ran to the backyard."],
        ),
        (
            "arithmetic/mixture-weighed-sample",
            "The mixture weighs 40 oz.",
            ["Mixture weighs 40 oz."],
        ),
        (
            "arithmetic/relative-priced-item",
            "Dena buys a hoop which costs $4.",
            ["Dena buys hoop which costs $4."],
        ),
        (
            "arithmetic/affine-frame-relation",
            "The baker booked 1 more pile than triple the number of piles that my mother Aven booked.",
            [
                "The target booked 1 more pile than triple the number of piles that my mother Aven books.",
                "The baker booked 1 more pile than triple the number of piles that my mother Aven books.",
            ],
        ),
        (
            "arithmetic/relative-item-multiple",
            "The bookstore grew 40 daffodils, twice as many roses as tulips.",
            ["The bookstore grew 40 daffodils, twice as many applications as taxis."],
        ),
    ]
    for rule_id, good, bads in cases:
        assert rule_id in _matched_rules(good, reg), (rule_id, good)
        for bad in bads:
            assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)

    # Past-to-present conditional eligibility stays valid with zero deficiencies
    elig = solve(
        "If John worked more than 6 hours per shift, John is eligible for overtime.",
        reg,
    )
    assert not elig.document.gaps

    # Office role ('president') resolves third-person possessive appositive cleanly
    pres = solve(
        "The president earned 30 more than thrice the number of pounds that his father Bira earned.",
        reg,
    )
    assert not pres.document.gaps

    # Present perfect + simple past pairs grammatically across comparison clauses
    assert "arithmetic/times-frame-relation-clause" in _matched_rules(
        "Aven has traveled to twice the number of islands Bira traveled to.",
        reg,
    )

    # Spoken-number indefinite article selection for currency symbols
    assert _expected_indefinite_article(_Filler(surface="£13", identity="pound sterling", value=13), reg) == "a"
    assert _expected_indefinite_article(_Filler(surface="£18", identity="pound sterling", value=18), reg) == "an"
    assert _expected_indefinite_article(_Filler(surface="$8", identity="dollar", value=8), reg) == "an"

    project = load_project(Path("projects/curated"))
    for rule_id in (
        "arithmetic/joint-saving-policy",
        "arithmetic/preparation-with-contribution-target",
        "arithmetic/measured-cohort-discount",
        "arithmetic/threshold-share-numeric",
        "arithmetic/measured-length-removal-with-purpose",
        "arithmetic/mixture-component-content-of-share",
        "arithmetic/inactive-period-saving-plan-explicit-copula",
        "arithmetic/coordinated-source-relative-contribution",
        "arithmetic/supplement-per-completed-service",
        "arithmetic/periodic-rate-every-span",
        "arithmetic/group-entry-rejections-single",
        "arithmetic/sequential-percent-remainder-partition",
        "arithmetic/resulting-measured-rate-until-event",
        "arithmetic/inventory-subtype-withdrawal-and-proportion",
        "arithmetic/resumed-account-context-relative-from-relative",
        "arithmetic/budget-purpose-fraction-owned-money",
        "arithmetic/owned-area-anchor",
        "arithmetic/individual-companions",
        "arithmetic/activity-threshold-eligibility",
        "arithmetic/mixture-weighed-sample",
        "arithmetic/relative-priced-item",
        "arithmetic/account-anaphoric-full-settlement",
        "arithmetic/affine-frame-relation",
        "arithmetic/relative-item-multiple",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)


def test_batch15_fixed_rules_boundaries_and_generation(reg) -> None:
    from rulekit.generation.sample import generate_candidate
    from rulekit.generation.workbench import GenerationWorkbench

    cases = [
        (
            "arithmetic/path-checkpoint-count-qualified",
            "After a while the bike drove through the ring that requires 9 left-hand turns.",
            ["After a while the bike drove through ring that requires 9 left-hand turns."],
        ),
        (
            "arithmetic/coordinated-fraction-of-remainder-transfer",
            "And put three fourths of the remainder into the piggy bank.",
            ["And put three fourths of remainder into piggy bank."],
        ),
        (
            "arithmetic/prior-basket-sales-2-front",
            "Last hour the sister sold 3 prints and 28 notebooks.",
            [
                "Previous hours the sister sell 0 prints and 28 notebooks.",
                "Last hour the sister sold 0 prints and 28 notebooks.",
            ],
        ),
        (
            "arithmetic/anaphoric-price-standard",
            "Competitions cost double the price.",
            ["Competitions costs double the price."],
        ),
        (
            "arithmetic/acquired-batch-counted-discard-negative-reason",
            "The man collects 14 guitars and again rejects seven ninths of them because they are not helpful.",
            ["The man collects 14 guitars and again rejects seven ninths of them because they were not helpful."],
        ),
        (
            "arithmetic/measured-ordinal-participant",
            "The second mum gains 50 millilitres.",
            ["Second mums gain 50 millilitres."],
        ),
        (
            "arithmetic/fractional-content-loss-as-stated-result",
            "The dog knocks the box over, so half the frosting spills.",
            [
                "Her light knocks box over, so half the frosting spill.",
                "The dog knocks the box over, so half the frosting spill.",
            ],
        ),
        (
            "arithmetic/scoped-account-projection-span",
            "The clerk works 15 years.",
            ["The closet works 15 years."],
        ),
        (
            "arithmetic/work-location-context",
            "The customer works in the classroom.",
            [
                "The customer works in classroom.",
                "The customer work in the classroom.",
            ],
        ),
        (
            "arithmetic/adjacent-carrier-fraction",
            "Each next basket held seven eighths as many marbles as the previous basket.",
            ["Each next basket held thirty sixths as many bike rides as the previous basket."],
        ),
        (
            "logic-arithmetic/dated-location-arrival",
            "Bira arrived at the garden yesterday.",
            ["Bira arrived at the upstairs yesterday."],
        ),
        (
            "arithmetic/remainder-to-owned-store",
            "The hunter puts the remaining earnings in his purse.",
            [
                "The hunter puts remaining earnings in its purse.",
                "The hunter puts the remaining earnings in its purse.",
            ],
        ),
        (
            "arithmetic/measured-component-comparison-2-fraction",
            "The gardener needed 10 teaspoons of salt, 13 yards of wire and three halves as many inches of ribbon as the number of pounds of butter.",
            [
                "To make berry together with other juices the gardener needed 10 teaspoons of salt, 13 yards of wire and eighteen halves as many inches of pizza as the number of pounds of snickers.",
            ],
        ),
        (
            "arithmetic/nested-attribute-shares",
            "Two fifths of thermoses are purple and three fourths of purple thermoses are giant.",
            ["Two fifths of caps are gold and three fourths of gold caps are silver."],
        ),
        (
            "arithmetic/affine-frame-relation-clause",
            "The horse catches 13 fewer than twice the number of spheres your boyfriend John catches.",
            ["The horse catches 13 fewer than twice the quantity of spheres your boyfriend John catches."],
        ),
        (
            "arithmetic/active-component-work-context",
            "The captain was fixing the shoebox.",
            [
                "The laptop were fixing the shoebox.",
                "The captain were fixing the shoebox.",
            ],
        ),
        (
            "arithmetic/per-measured-input-calibration",
            "For each kilogram of flour the grandmother collects 90 gallons.",
            ["For each kilogram of nachos the grandmother collect 90 gallons."],
        ),
        (
            "arithmetic/group-total-leading-marker-existential",
            "Altogether there were 19 leaks.",
            ["Total there were 19 leaks."],
        ),
        (
            "arithmetic/fractional-session-distributive",
            "The mason spends nine tenths of an hour every day washing and cleaning his fish.",
            [
                "The mason pay nine tenths of seconds every day washing and cleaning their blue-gill.",
                "The mason spends nine tenths of seconds every day washing and cleaning his fish.",
            ],
        ),
        (
            "arithmetic/fixed-block-with-excess-rate",
            "The worker earns $35 if he works for 8 hours a day, and receives an additional $11 for each hour of overtime.",
            [
                "The company earns $35 if they work for 11 hours a minute, and received additional £11 for each month of overtime.",
            ],
        ),
        (
            "arithmetic/resource-budget-opening",
            "Mira has a budget of 60 pounds sterling.",
            ["The budget of 60 pounds sterling."],
        ),
        (
            "arithmetic/equal-resource-transfer-length",
            "The sister transferred 11 cm of rope equally to 60 birds.",
            ["The sister transferred 11 cm of rope equally into 60 birds."],
        ),
        (
            "arithmetic/arrival-of-indexed-delivery",
            "Then, Fia's trucks arrive at dusk.",
            [
                "Then, Fia's trucks arrives at morning.",
                "Then, Fia's trucks arrive at morning.",
            ],
        ),
        (
            "arithmetic/measured-resource-removal-mass-counted-purpose",
            "The partner uses 15 oz of spaghetti for 17 models.",
            ["The partner use 15 oz of spaghetti for 17 models."],
        ),
        (
            "arithmetic/measured-length-removal-with-cause",
            "The cashier discarded 5 cm of ribbon due to rain.",
            [
                "The cashier discarded 0 cm of cream cheese due to rain.",
                "The cashier discarded 5 cm of cream cheese due to rain.",
            ],
        ),
        (
            "arithmetic/cash-carried-and-returned",
            "The friend brought 8 cents with him and left with 9 cents.",
            ["The friend brought 8 cents with him and leave with 9 cents."],
        ),
        (
            "arithmetic/bounded-completed-service",
            "Last month the boy mowed 35 lawns.",
            [
                "Last day the boy mowed 35 lawns.",
                "Current days the boy mowed 35 lawns.",
            ],
        ),
        (
            "arithmetic/goal-desire-quantity",
            "Mary hoped to earn 11 grants.",
            [
                "Mary hoped to play 11 diaries.",
                "Aven wants to earn 13 elephants.",
                "Mary hoped to plant 5 diaries.",
            ],
        ),
        (
            "arithmetic/goal-desire-quantity",
            "Mary hoped to play 5 games.",
            ["Mary hoped to play 5 diaries."],
        ),
        (
            "arithmetic/measured-content-spill",
            "The turtle spills 9 millilitres of milk from the aquarium.",
            ["The turtle spills 9 millilitres of ice from the aquarium."],
        ),
        (
            "arithmetic/stated-monetary-deduction",
            "The customer paid 6 pounds sterling for the processing fee.",
            [
                "The customer pay 6 pounds sterling for processing fee.",
                "The customer paid 6 pounds sterling for processing fee.",
            ],
        ),
        (
            "arithmetic/ordinal-event-rate",
            "The first jaguar jumps once per semester.",
            [
                "The first blowfish jump once per semester.",
                "The first jaguar jump once per semester.",
            ],
        ),
        (
            "arithmetic/stock-with-absent-subtype",
            "John has 18 regular newspapers and no normal newspapers.",
            ["John have 18 regular newspapers and no normal newspapers."],
        ),
        (
            "arithmetic/indexed-site-population",
            "The second road has 13 shops.",
            [
                "Second road owns 13 shops.",
                "The second road owns 13 shops.",
            ],
        ),
        (
            "arithmetic/regular-price-of-offering",
            "The normal cost of the crayon is $40.",
            ["The normal costs of the crayon is $40."],
        ),
    ]
    for rule_id, good, bads in cases:
        assert rule_id in _matched_rules(good, reg), (rule_id, good)
        for bad in bads:
            assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)

    # Existential premise total discharges copula subject obligation with zero deficiencies
    exist = solve("There were 28 episodes total.", reg)
    assert "arithmetic/existential-premise-total" in _matched_rules(
        "There were 28 episodes total.", reg
    )
    assert not exist.document.gaps

    project = load_project(Path("projects/curated"))
    for rule_id in (
        "arithmetic/path-checkpoint-count-qualified",
        "arithmetic/coordinated-fraction-of-remainder-transfer",
        "arithmetic/prior-basket-sales-2-front",
        "arithmetic/anaphoric-price-standard",
        "arithmetic/acquired-batch-counted-discard-negative-reason",
        "arithmetic/measured-ordinal-participant",
        "arithmetic/fractional-content-loss-as-stated-result",
        "arithmetic/scoped-account-projection-span",
        "arithmetic/work-location-context",
        "arithmetic/adjacent-carrier-fraction",
        "arithmetic/existential-premise-total",
        "logic-arithmetic/dated-location-arrival",
        "arithmetic/remainder-to-owned-store",
        "arithmetic/measured-component-comparison-2-fraction",
        "arithmetic/nested-attribute-shares",
        "arithmetic/affine-frame-relation-clause",
        "arithmetic/active-component-work-context",
        "arithmetic/per-measured-input-calibration",
        "arithmetic/group-total-leading-marker-existential",
        "arithmetic/fractional-session-distributive",
        "arithmetic/fixed-block-with-excess-rate",
        "arithmetic/equal-resource-transfer-length",
        "arithmetic/arrival-of-indexed-delivery",
        "arithmetic/measured-resource-removal-mass-counted-purpose",
        "arithmetic/measured-length-removal-with-cause",
        "arithmetic/cash-carried-and-returned",
        "arithmetic/bounded-completed-service",
        "arithmetic/goal-desire-quantity",
        "arithmetic/measured-content-spill",
        "arithmetic/stated-monetary-deduction",
        "arithmetic/ordinal-event-rate",
        "arithmetic/stock-with-absent-subtype",
        "arithmetic/indexed-site-population",
        "arithmetic/regular-price-of-offering",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=42, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)

    # Exploration probe filtering handles attribute_compatible, modifier_host_compatible, and preceding_possessive_state
    from rulekit.generation.exploration import choose_exploration_target

    for skipped_rule in (
        "arithmetic/anchored-relation",
        "arithmetic/partition-attribute-of-noun",
    ):
        sel = choose_exploration_target(
            project,
            rule_id=skipped_rule,
            seed=150820261,
            objective="least_attempted_rule",
        )
        wb_cand = generate_candidate(
            project,
            rule_id=sel.rule_id,
            seed=150820261,
            locked_bindings=sel.locked_bindings,
            generation_mode="strict",
        )
        assert wb_cand.target_status in {"matched", "shadowed"}, (
            skipped_rule,
            wb_cand.sentence,
        )


def test_batch16_fixed_rules_boundaries_and_generation(reg):
    """Batch 16 reviewed-premise boundaries, skip probe, and strict regeneration."""
    cases = [
        (
            "arithmetic/package-purchase-line",
            "They order 5 barrels of oil for 30 pounds sterling per barrel.",
            ["They order 5 barrels of charm for 30 pounds sterling per barrel."],
        ),
        (
            "arithmetic/possessed-location-collection-context",
            "The principal owns a school with seashells.",
            ["The one-tenth has a festival with first names."],
        ),
        (
            "arithmetic/bounded-process-rates",
            "The file, 20 kilobytes in size, downloads at the rate of 7 kilobytes per second for the first 4 kilobytes, and then 9 kilobytes per second thereafter.",
            [
                "Song, 6 kilobytes in size, downloads at the rate of 7 kilobytes per workweek for first 36 kilobytes, and then 70 kilobytes per workweek thereafter.",
                "The file, 6 kilobytes in size, downloads at the rate of 7 kilobytes per second for the first 36 kilobytes, and then 9 kilobytes per second thereafter.",
            ],
        ),
        (
            "arithmetic/named-installment-duration",
            "Aven is 14 minutes long.",
            ["Aven is 14 workweeks."],
        ),
        (
            "arithmetic/partitioned-activity-opening",
            "The magician finishes the test split into 2 pieces.",
            ["The magician finishes test split into 2 pieces."],
        ),
        (
            "arithmetic/conjoined-journey-durations",
            "It took John 5 minutes to walk to work and 7 days to ride his boat to the office.",
            ["It took John 0 minutes to walk to work and 7 days to ride her boat to the office."],
        ),
        (
            "arithmetic/elliptic-relative-day-quantities",
            "On Tuesday, eight ninths fewer than on Sunday, and on Thursday, 90 more outfits than on Sunday.",
            ["On Tuesday, eight ninths younger than on Sunday, and on Thursday, 90 more outfits than on Sunday."],
        ),
        (
            "arithmetic/path-gap-and-exit-word-word-reference11",
            "After the first turn it drives a little further and at the second turn it immediately exits the tunnel.",
            ["After the second turn it drives a little further and at the first turn it immediately exits the tunnel."],
        ),
        (
            "arithmetic/ordered-batch-event-share",
            "Of the first 40 models the tailor collected two-fifths of them.",
            [
                "Of first 40 crafts the duck met two-fifths of them.",
                "Of the first 40 crafts the duck met two-fifths of them.",
            ],
        ),
        (
            "arithmetic/acquired-batch-counted-classify",
            "The teacher downloaded 20 files and again realized that two-fifths of those were irrelevant.",
            [
                "The lion downloaded 20 files and again realized that two-fifths of those were irrelevant.",
                "The teacher downloaded 20 files and again realize that six sixths of those were irrelevant.",
                "The teacher downloaded 20 files and again realizes that two-fifths of those were irrelevant.",
                "The lion downloaded 20 files and again realize that six sixths of those were irrelevant.",
                "The lion downloaded 20 files and again realizes that two-fifths of those were irrelevant.",
            ],
        ),
        (
            "arithmetic/goal-desire-quantity",
            "Dena wants to bake 13 cakes.",
            ["Dena wants to bake 13 initial payments."],
        ),
        (
            "arithmetic/order-purpose-context",
            "The brunette ordered clothes for the restaurant.",
            [
                "The brunette order clothes for restaurant.",
                "The brunette ordered clothes for restaurant.",
            ],
        ),
        (
            "arithmetic/fraction-of-personal-holding-spent",
            "The friend used one-eighth of what she had for the mitten.",
            ["The friend used one-eighth of what it had for the mitten."],
        ),
        (
            "arithmetic/counted-single-package-unit-quote",
            "1 serving of carrots costs £5.",
            [
                "1 serving of carrot costs £0 each.",
                "1 serving of carrot costs £5.",
                "1 serving of carrots costs £0.",
            ],
        ),
        (
            "arithmetic/measured-requirements-1",
            "To make a pear together with other items the mom needs 80 cups of salt.",
            [],
        ),
        (
            "arithmetic/referential-stored-resource-loss-except-for",
            "Their dog ate all the money in the savings except for £1.",
            ["Their desktop eats all the money in the savings except for £1."],
        ),
        (
            "arithmetic/group-entry-rejections-pair",
            "The merchandiser denies one-fifth of 11 travelers from Bira and six ninths of 40 scientists from Bira.",
            ["The merchandiser denies one-fifth 11 travelers from Bira and six ninths 40 scientists from Bira."],
        ),
        (
            "arithmetic/fixed-block-with-excess-rate",
            "The butcher earns $7 if he works for 8 months a year and receives an additional $70 for each month of overtime.",
            [
                "The butcher earns $7 if he works for 90 months a year and receives the additional $70 for each month of overtime.",
                "The butcher earns $7 if he works for 90 months a year and receives an additional $70 for each month of overtime.",
                "The butcher earns $7 if he works for 8 months a year and receives the additional $70 for each month of overtime.",
            ],
        ),
        (
            "arithmetic/dated-account-activity-relative",
            "The cow sorted for 4 months during the previous year.",
            [
                "The cow sorted for 19 years during current second.",
                "The cow sorted for 19 years during the previous second.",
            ],
        ),
        (
            "arithmetic/whole-sections-completed",
            "Studying for his project, the clerk listened to 28 sections of the podcast before 8 o'clock.",
            [
                "Studying for his project, the clerk listened to 28 sections of podcast before 28 o'clock.",
                "Studying for his project, the clerk listened to 28 sections of the podcast before 28 o'clock.",
            ],
        ),
        (
            "arithmetic/fractional-container-fill-with-departure",
            "The partner filled them halfway and went to answer the phone.",
            ["The partner filled them halfway and goes to answer the phone."],
        ),
        (
            "arithmetic/participant-from-source-inventory",
            "The dog-walker received money from the grant and the fee.",
            ["The dog-walker received from the grant and the fee."],
        ),
        (
            "arithmetic/sale-with-supplemental-receipt",
            "Within 50 days, the father sold 13 poems and was given 14 additional cents from a coworker.",
            [
                "Within 50 days, the father sell 13 poems and was given 14 additional cents from coworker.",
                "Within 50 days, the father sold 13 poems and was given 14 additional cents from coworker.",
            ],
        ),
        (
            "arithmetic/mixture-blending",
            "The conveyor combines sugar water with a gas mixture in the drum.",
            ["The conveyor combines sugar water with gas mixture in the drum."],
        ),
        (
            "arithmetic/measured-output-input-requirement",
            "12-quart vessels of oil use 20 litres of milk.",
            [
                "12-quart vessels of gem use 20 litres of crayon.",
                "12-quart vessels of oil use 20 litres of crayon.",
            ],
        ),
    ]
    for rule_id, good, bads in cases:
        assert rule_id in _matched_rules(good, reg), (rule_id, good)
        for bad in bads:
            assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)

    # Optional purpose prefix in measured-requirements-1 rejects bare singular count product / non-generic companion
    good_req = solve("To make a pear together with other items the mom needs 80 cups of salt.", reg)
    assert not good_req.document.gaps
    assert any(
        getattr(f, "product", None) == "pear"
        for f in good_req.store.facts
    )
    for bad_req_sent in (
        "To make pear together with other stationery the mom needs 80 cups of salt.",
        "To make a pear together with other stationery the mom needs 80 cups of salt.",
    ):
        bad_req = solve(bad_req_sent, reg)
        assert not any(
            getattr(f, "product", None) == "pear"
            for f in bad_req.store.facts
        ), bad_req_sent

    # Zero deficiencies on fixed pronoun/preposition obligation rules
    for clean_sent in (
        "Everything needs 14 tortillas except for 1 rebate which needs 1.",
        "Their dog ate all the money in the savings except for £1.",
        "It took John 70 weeks to bike to the office and 15 days to ride his scooter to work.",
    ):
        res = solve(clean_sent, reg)
        assert not res.document.gaps, (clean_sent, res.document.gaps)

    from rulekit.generation import generate_candidate

    project = load_project(Path("projects/curated"))
    for rule_id in (
        "arithmetic/package-purchase-line",
        "arithmetic/possessed-location-collection-context",
        "arithmetic/bounded-process-rates",
        "arithmetic/named-installment-duration",
        "arithmetic/partitioned-activity-opening",
        "arithmetic/conjoined-journey-durations",
        "arithmetic/elliptic-relative-day-quantities",
        "arithmetic/path-gap-and-exit-word-word-reference11",
        "arithmetic/ordered-batch-event-share",
        "arithmetic/acquired-batch-counted-classify",
        "arithmetic/goal-desire-quantity",
        "arithmetic/order-purpose-context",
        "arithmetic/fraction-of-personal-holding-spent",
        "arithmetic/counted-single-package-unit-quote",
        "arithmetic/measured-requirements-1",
        "arithmetic/referential-stored-resource-loss-except-for",
        "arithmetic/group-entry-rejections-pair",
        "arithmetic/fixed-block-with-excess-rate",
        "arithmetic/dated-account-activity-relative",
        "arithmetic/whole-sections-completed",
        "arithmetic/fractional-container-fill-with-departure",
        "arithmetic/participant-from-source-inventory",
        "arithmetic/sale-with-supplemental-receipt",
        "arithmetic/mixture-blending",
        "arithmetic/measured-output-input-requirement",
        "arithmetic/container-package-groups-totality-transfer",
        "arithmetic/per-item-requirement-with-counted-exception",
        "arithmetic/hypothetical-text-remove-from-ratio-elided",
    ):
        cand = generate_candidate(project, rule_id=rule_id, seed=101, generation_mode="strict")
        assert cand.target_status == "matched", (rule_id, cand.sentence)
        assert not cand.deficiencies, (rule_id, cand.deficiencies, cand.sentence)

    # Read-only exploration probe check for previously skipped possessed-after-possessive rule
    from rulekit.generation.exploration import choose_exploration_target

    sel = choose_exploration_target(
        project,
        rule_id="arithmetic/hypothetical-text-remove-from-ratio-elided",
        seed=161220279,
        objective="least_attempted_rule",
    )
    wb_cand = generate_candidate(
        project,
        rule_id=sel.rule_id,
        seed=161220279,
        locked_bindings=sel.locked_bindings,
        generation_mode="strict",
    )
    assert wb_cand.target_status == "matched", wb_cand.sentence
    assert not wb_cand.deficiencies, (wb_cand.deficiencies, wb_cand.sentence)

