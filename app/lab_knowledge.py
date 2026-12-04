"""Built-in knowledge about common lab tests (Indian full-body check-up panels).

For every test: which body system it belongs to, what it measures, what a
high / low value usually means, optional standard adult range (used only when
the report itself prints no range) and optional clinical bands.

Plain-language, educational wording only - this is not a diagnosis.
"""
from __future__ import annotations

import re

CATEGORIES: dict[str, dict] = {
    "diabetes": {"label": "Blood sugar", "icon": "🍬"},
    "heart": {"label": "Heart & cholesterol", "icon": "❤️"},
    "liver": {"label": "Liver", "icon": "🟤"},
    "kidney": {"label": "Kidney & minerals", "icon": "💧"},
    "blood": {"label": "Blood count (CBC)", "icon": "🩸"},
    "thyroid": {"label": "Thyroid", "icon": "🦋"},
    "vitamins": {"label": "Vitamins", "icon": "☀️"},
    "inflammation": {"label": "Inflammation", "icon": "🔥"},
    "urine": {"label": "Urine", "icon": "🧫"},
    "other": {"label": "Other tests", "icon": "🧪"},
}

# Each entry: id, pattern (regex on normalised name), category, what, high, low,
# optional: context ("urine"), std (lo, hi), bands [(upper_exclusive, label)], critical (lo, hi)
TESTS: list[dict] = [
    # ---------------- urine (must come first: "Glucose", "Bilirubin", "Blood" also exist in blood panels)
    {"id": "u_colour", "pattern": r"^colou?r$", "category": "urine", "context": "urine",
     "what": "Colour of urine. Pale yellow is normal; it gets darker when you drink less water."},
    {"id": "u_appearance", "pattern": r"appearance|clarity|transparency", "category": "urine", "context": "urine",
     "what": "Whether urine is clear or cloudy. Cloudy urine can mean infection, crystals or mucus."},
    {"id": "u_volume", "pattern": r"^volume$", "category": "urine", "context": "urine",
     "what": "Amount of urine sample given for the test. It is not a health marker."},
    {"id": "u_sg", "pattern": r"specific gravity", "category": "urine", "context": "urine",
     "what": "How concentrated the urine is.", "high": "Concentrated urine - often from drinking too little water.",
     "low": "Very dilute urine - from drinking a lot of water, or sometimes a kidney concentrating problem."},
    {"id": "u_ph", "pattern": r"^ph$|reaction", "category": "urine", "context": "urine",
     "what": "Acidity of urine.", "high": "Alkaline urine - can be seen with some urine infections or certain diets.",
     "low": "Acidic urine - can be seen with high-protein diets, dehydration or uncontrolled diabetes."},
    {"id": "u_glucose", "pattern": r"glucose|sugar", "category": "urine", "context": "urine",
     "what": "Sugar in urine. Normally there is none.",
     "abnormal": "Sugar in urine usually means blood sugar is high (above about 180 mg/dL)."},
    {"id": "u_protein", "pattern": r"protein|albumin", "category": "urine", "context": "urine",
     "what": "Protein in urine. Normally negative or trace.",
     "abnormal": "Protein in urine can be from fever, heavy exercise, infection, or early kidney damage (diabetes, high BP)."},
    {"id": "u_ketone", "pattern": r"ketone", "category": "urine", "context": "urine",
     "what": "Ketones form when the body burns fat for energy.",
     "abnormal": "Ketones appear with fasting, vomiting, very low-carb diets or uncontrolled diabetes."},
    {"id": "u_urobilinogen", "pattern": r"urobilinogen", "category": "urine", "context": "urine",
     "what": "A breakdown product of bilirubin.", "abnormal": "Abnormal levels may point to liver problems or breakdown of red blood cells."},
    {"id": "u_bilirubin", "pattern": r"bilirubin|bile", "category": "urine", "context": "urine",
     "what": "Bilirubin in urine. Normally absent.", "abnormal": "Bilirubin in urine can be a sign of a liver or bile-duct problem."},
    {"id": "u_nitrite", "pattern": r"nitrite", "category": "urine", "context": "urine",
     "what": "Nitrite is made by some bacteria.", "abnormal": "Positive nitrite suggests a bacterial urine infection."},
    {"id": "u_blood", "pattern": r"^blood$|occult blood|haemoglobin|hemoglobin", "category": "urine", "context": "urine",
     "what": "Traces of blood in urine.", "abnormal": "Blood in urine can be from infection, stones, periods (in women), or kidney problems."},
    {"id": "u_le", "pattern": r"leu[ck]ocyte esterase", "category": "urine", "context": "urine",
     "what": "An enzyme from white blood cells.", "abnormal": "Positive result suggests urine infection or inflammation."},
    {"id": "u_pus", "pattern": r"pus cells?|wbc|leu[ck]ocytes", "category": "urine", "context": "urine", "std": (0, 5),
     "what": "White blood cells in urine (per high-power field).", "high": "Raised pus cells suggest a urine infection or inflammation."},
    {"id": "u_epi", "pattern": r"epithelial", "category": "urine", "context": "urine", "std": (0, 5),
     "what": "Cells shed from the lining of the urinary tract.", "high": "High numbers usually mean the sample was contaminated; occasionally inflammation."},
    {"id": "u_rbc", "pattern": r"^rbcs?$|red blood cells|erythrocytes", "category": "urine", "context": "urine",
     "what": "Red blood cells in urine.", "abnormal": "Red cells in urine can be from infection, stones or kidney problems."},
    {"id": "u_cast", "pattern": r"casts?", "category": "urine", "context": "urine",
     "what": "Tube-shaped particles formed in the kidney.", "abnormal": "Casts can indicate kidney disease."},
    {"id": "u_crystal", "pattern": r"crystals?", "category": "urine", "context": "urine",
     "what": "Mineral crystals in urine.", "abnormal": "Crystals can come from diet or dehydration and may increase stone risk."},
    {"id": "u_bacteria", "pattern": r"bacteria", "category": "urine", "context": "urine",
     "what": "Bacteria in urine.", "abnormal": "Bacteria suggest infection or a contaminated sample."},
    {"id": "u_yeast", "pattern": r"yeast|budding", "category": "urine", "context": "urine",
     "what": "Yeast (fungus) cells in urine.", "abnormal": "Yeast can indicate a fungal infection, more common with high sugar."},
    {"id": "u_other", "pattern": r"others?|amorphous|mucus", "category": "urine", "context": "urine",
     "what": "Other material seen under the microscope."},

    # ---------------- blood sugar
    {"id": "hba1c", "pattern": r"hba1c|glyco?sylated|glycated", "category": "diabetes",
     "what": "Average blood sugar over the last 2-3 months.",
     "high": "Your average blood sugar has been higher than normal over the past few months.",
     "low": "Unusually low - can be seen with anaemia or blood loss.",
     "bands": [(5.7, "Normal"), (6.5, "Prediabetes range (5.7-6.4%)"), (None, "Diabetes range (6.5% or above)")],
     "critical": (None, 9.0)},
    {"id": "eag", "pattern": r"average (estimated )?glucose|estimated average glucose|eag", "category": "diabetes",
     "what": "Your HbA1c converted into an average sugar level in mg/dL."},
    {"id": "fbs", "pattern": r"glucose\s*fasting|fasting\s*(blood\s*)?(glucose|sugar)|^fbs", "category": "diabetes",
     "what": "Blood sugar after 8-12 hours without food.",
     "high": "Fasting sugar is above normal - the body is not handling sugar well.",
     "low": "Low sugar (hypoglycaemia) - can cause shakiness, sweating, dizziness.",
     "bands": [(100, "Normal"), (126, "Prediabetes range (100-125)"), (None, "Diabetes range (126 or above)")],
     "critical": (54, 250)},
    {"id": "ppbs", "pattern": r"post ?prandial|pp(bs)?\b|after (meal|food)", "category": "diabetes",
     "what": "Blood sugar 2 hours after a meal.", "high": "Sugar rises too much after meals.",
     "low": "Low sugar after meals.", "critical": (54, 300)},
    {"id": "rbs", "pattern": r"random (blood )?(glucose|sugar)|^glucose$", "category": "diabetes",
     "what": "Blood sugar at any time of day.", "high": "Blood sugar is high.", "low": "Blood sugar is low.",
     "critical": (54, 300)},

    # ---------------- inflammation
    {"id": "crp", "pattern": r"c ?reactive protein|\bcrp\b", "category": "inflammation",
     "what": "A marker of inflammation or infection in the body.",
     "high": "Raised CRP means inflammation or infection somewhere in the body.",
     "critical": (None, 100)},
    {"id": "esr", "pattern": r"\besr\b|sedimentation", "category": "inflammation",
     "what": "A general marker of inflammation.", "high": "Raised ESR can be seen with infection, inflammation or anaemia."},

    # ---------------- liver
    {"id": "bili_d", "pattern": r"bilirubin\s*(direct|conjugated)|direct bilirubin", "category": "liver",
     "what": "Bilirubin processed by the liver.", "high": "Can point to a liver or bile-duct problem."},
    {"id": "bili_i", "pattern": r"bilirubin\s*(indirect|unconjugated)|indirect bilirubin", "category": "liver",
     "what": "Bilirubin not yet processed by the liver.",
     "high": "Often due to Gilbert syndrome (harmless) or faster breakdown of red blood cells."},
    {"id": "bili_t", "pattern": r"bilirubin", "category": "liver",
     "what": "A yellow pigment from old red blood cells, cleared by the liver.",
     "high": "High bilirubin can cause yellow eyes/skin (jaundice) - from liver problems, bile blockage or red cell breakdown."},
    {"id": "ast_alt_ratio", "pattern": r"sgot\s*/\s*sgpt|ast\s*/\s*alt|de ritis", "category": "liver",
     "what": "Ratio of the two liver enzymes AST and ALT.",
     "low": "A ratio below 1 (ALT higher than AST) is common in fatty liver.",
     "high": "A ratio above 2 can be seen with alcohol-related liver injury."},
    {"id": "ast", "pattern": r"aspartate|\bsgot\b|\bast\b", "category": "liver",
     "what": "A liver enzyme (also found in muscle and heart).",
     "high": "Raised AST can be due to liver strain, alcohol, fatty liver, medicines or heavy exercise.", "critical": (None, 250)},
    {"id": "alt", "pattern": r"alanine|\bsgpt\b|\balt\b", "category": "liver",
     "what": "The main liver enzyme. It rises when liver cells are stressed.",
     "high": "Raised ALT usually means liver cells are under stress - common causes are fatty liver, alcohol, medicines or hepatitis.",
     "critical": (None, 250)},
    {"id": "alp", "pattern": r"alkaline phosphatase|\balp\b", "category": "liver",
     "what": "An enzyme from the liver, bile ducts and bones.",
     "high": "Can rise with bile-duct blockage or bone conditions (normal in growing children).",
     "low": "Rarely important; can be seen with zinc or magnesium deficiency."},
    {"id": "ggt", "pattern": r"gamma|\bggt\b|\bggtp\b", "category": "liver",
     "what": "A liver enzyme that is very sensitive to alcohol, fatty liver and some medicines.",
     "high": "Raised GGT is commonly linked to alcohol use, fatty liver, bile-duct problems or certain medicines."},
    {"id": "a_g_ratio", "pattern": r"a\s*/\s*g|albumin\s*/\s*globulin", "category": "liver",
     "what": "Balance between the two main blood proteins.",
     "low": "A low ratio can be seen with chronic inflammation, liver or kidney disease.", "high": "Usually not significant."},
    {"id": "albumin", "pattern": r"albumin", "category": "liver",
     "what": "The main protein made by the liver.",
     "low": "Low albumin can be due to poor nutrition, liver disease or protein loss through the kidneys.",
     "high": "Usually due to dehydration."},
    {"id": "globulin", "pattern": r"globulin", "category": "liver",
     "what": "Proteins that include antibodies.", "high": "Can rise with chronic infection or inflammation.",
     "low": "Can be seen with weak immunity or liver disease."},
    {"id": "protein", "pattern": r"total protein|^protein", "category": "liver",
     "what": "Total protein in the blood.", "high": "Can be due to dehydration or chronic inflammation.",
     "low": "Can be due to poor nutrition, liver or kidney disease."},

    # ---------------- kidney & minerals
    {"id": "bun_creat", "pattern": r"bun\s*/\s*creatinine", "category": "kidney", "std": (10, 20),
     "what": "Ratio of urea nitrogen to creatinine.",
     "high": "Often from dehydration or high-protein intake.", "low": "Can be seen with low-protein diet or liver conditions."},
    {"id": "urea_creat", "pattern": r"urea\s*/\s*creatinine", "category": "kidney",
     "what": "Ratio of urea to creatinine; helps doctors judge hydration and kidney function."},
    {"id": "egfr", "pattern": r"gfr|glomerular", "category": "kidney", "std": (90, None),
     "what": "Estimated filtering power of your kidneys (mL/min).",
     "low": "Kidney filtering is lower than ideal.",
     "bands": [(15, "Kidney failure range (<15)"), (30, "Severely reduced (15-29)"), (45, "Moderately to severely reduced (30-44)"),
               (60, "Mildly to moderately reduced (45-59)"), (90, "Mildly reduced (60-89)"), (None, "Normal (90 or above)")]},
    {"id": "creatinine", "pattern": r"creatinine", "category": "kidney",
     "what": "A waste product from muscles, cleared by the kidneys.",
     "high": "Kidneys may not be filtering well; dehydration, high-protein diet or supplements can also raise it.",
     "low": "Usually due to low muscle mass - rarely important.", "critical": (None, 3.0)},
    {"id": "bun", "pattern": r"blood urea nitrogen|\bbun\b", "category": "kidney",
     "what": "Nitrogen from urea, a protein waste product.",
     "high": "Can be due to dehydration, high-protein diet or reduced kidney function.", "low": "Can be seen with low-protein diet."},
    {"id": "urea", "pattern": r"urea", "category": "kidney",
     "what": "A waste product of protein, cleared by the kidneys.",
     "high": "Can be due to dehydration, high-protein diet or reduced kidney function.", "low": "Can be seen with low-protein diet or liver conditions."},
    {"id": "uric", "pattern": r"uric acid", "category": "kidney",
     "what": "A waste product from purines (red meat, sea food, alcohol).",
     "high": "High uric acid can cause gout (painful joints) and kidney stones.", "low": "Rarely important."},
    {"id": "calcium", "pattern": r"calcium", "category": "kidney",
     "what": "A mineral for bones, muscles and nerves.",
     "high": "Can be due to parathyroid gland problems or excess vitamin D/calcium supplements.",
     "low": "Often due to low vitamin D or low albumin."},
    {"id": "phosphorus", "pattern": r"phosph(orus|ate)", "category": "kidney",
     "what": "A mineral that works with calcium for bones.", "high": "Can be seen with kidney problems.",
     "low": "Can be seen with poor nutrition or vitamin D deficiency."},
    {"id": "sodium", "pattern": r"sodium", "category": "kidney",
     "what": "Salt balance in the blood.", "high": "Usually due to dehydration.",
     "low": "Can be due to vomiting, diarrhoea, some BP medicines or drinking excess water.", "critical": (125, 155)},
    {"id": "potassium", "pattern": r"potassium", "category": "kidney",
     "what": "A mineral important for heart rhythm and muscles.", "high": "Can be due to kidney problems or some medicines.",
     "low": "Can be due to vomiting, diarrhoea or some medicines.", "critical": (3.0, 6.0)},
    {"id": "chloride", "pattern": r"chloride", "category": "kidney",
     "what": "A salt that keeps fluids and acid-base balanced.", "high": "Usually due to dehydration.", "low": "Can be due to vomiting."},

    # ---------------- lipids (ratios before single items)
    {"id": "tc_hdl", "pattern": r"(total )?chol\w*\s*/\s*hdl", "category": "heart",
     "what": "Total cholesterol divided by HDL - a heart-risk ratio.", "high": "A higher ratio means higher heart risk."},
    {"id": "ldl_hdl", "pattern": r"ldl\s*/\s*hdl", "category": "heart",
     "what": "LDL divided by HDL - a heart-risk ratio.", "high": "A higher ratio means higher heart risk."},
    {"id": "hdl_ldl", "pattern": r"hdl\s*/\s*ldl", "category": "heart",
     "what": "HDL divided by LDL - higher is better.", "low": "A low ratio means higher heart risk."},
    {"id": "nonhdl", "pattern": r"non\s*hdl", "category": "heart",
     "what": "All the 'bad' cholesterol types together (total minus HDL).",
     "high": "Raised non-HDL cholesterol increases long-term risk of heart attack and stroke.",
     "bands": [(130, "Desirable"), (160, "Borderline high (130-159)"), (190, "High (160-189)"), (None, "Very high (190 or above)")]},
    {"id": "vldl", "pattern": r"vldl", "category": "heart",
     "what": "Cholesterol carried with triglycerides.", "high": "Usually rises with high triglycerides."},
    {"id": "ldl", "pattern": r"\bldl\b", "category": "heart",
     "what": "'Bad' cholesterol that can build up in blood vessels.",
     "high": "High LDL slowly clogs arteries and raises heart attack and stroke risk.",
     "bands": [(100, "Optimal"), (130, "Near optimal (100-129)"), (160, "Borderline high (130-159)"),
               (190, "High (160-189)"), (None, "Very high (190 or above)")]},
    {"id": "hdl", "pattern": r"\bhdl\b", "category": "heart",
     "what": "'Good' cholesterol that removes extra cholesterol from blood vessels.",
     "low": "Low HDL raises heart risk. Exercise is the best way to raise it.", "high": "High HDL is generally protective.",
     "bands": [(40, "Low - heart risk"), (60, "Acceptable (40-59)"), (None, "Protective (60 or above)")]},
    {"id": "tg", "pattern": r"triglyceride", "category": "heart",
     "what": "Fat in the blood that rises with sugar, refined carbs and alcohol.",
     "high": "High triglycerides raise heart risk and are linked to sugar, refined carbs, alcohol and belly fat.",
     "bands": [(150, "Normal"), (200, "Borderline high (150-199)"), (500, "High (200-499)"), (None, "Very high (500 or above)")],
     "critical": (None, 500)},
    {"id": "tc", "pattern": r"cholesterol", "category": "heart",
     "what": "Total amount of cholesterol in the blood.",
     "high": "High cholesterol can build up in arteries over time and raise heart risk.",
     "bands": [(200, "Desirable"), (240, "Borderline high (200-239)"), (None, "High (240 or above)")]},

    # ---------------- blood count (absolute counts before percentages)
    {"id": "anc", "pattern": r"absolute neutrophil|\banc\b", "category": "blood",
     "what": "Number of neutrophils (infection-fighting cells).",
     "high": "Usually seen with bacterial infection or stress.", "low": "Lower resistance to infection."},
    {"id": "alc", "pattern": r"absolute lymphocyte|\balc\b", "category": "blood",
     "what": "Number of lymphocytes (immune cells).", "high": "Often seen with viral infection.", "low": "Can be seen after viral illness or with weak immunity."},
    {"id": "amc", "pattern": r"absolute monocyte", "category": "blood",
     "what": "Number of monocytes.", "high": "Can be seen during recovery from infection or with chronic inflammation."},
    {"id": "aec", "pattern": r"absolute eosinophil|\baec\b", "category": "blood",
     "what": "Number of eosinophils (allergy cells).", "high": "Seen with allergies, asthma or worm infections."},
    {"id": "abc", "pattern": r"absolute basophil", "category": "blood",
     "what": "Number of basophils.", "high": "Rarely significant on its own.", "low": "A slightly low value is usually not significant."},
    {"id": "hb", "pattern": r"ha?emoglobin|^hb\b|\bhgb\b", "category": "blood",
     "what": "The protein in red blood cells that carries oxygen.",
     "high": "Can be due to dehydration, smoking or living at high altitude.",
     "low": "Low haemoglobin means anaemia - can cause tiredness, weakness and breathlessness.", "critical": (8, None)},
    {"id": "tlc", "pattern": r"total leu[ck]ocyte|\btlc\b|\bwbc\b|white blood", "category": "blood",
     "what": "Total white blood cells - your infection-fighting cells.",
     "high": "Often due to infection, inflammation or stress.", "low": "Can be seen after viral infections or with some medicines.",
     "critical": (2, 20)},
    {"id": "pcv", "pattern": r"ha?ematocrit|\bpcv\b|\bhct\b", "category": "blood",
     "what": "Percentage of blood made up of red cells.", "high": "Can be due to dehydration or smoking.", "low": "Usually goes with anaemia."},
    {"id": "rbc", "pattern": r"red blood cell|\brbc\b", "category": "blood",
     "what": "Number of red blood cells.",
     "high": "A high count with small red cells is a typical sign of thalassaemia trait; can also be from dehydration or smoking.",
     "low": "Usually goes with anaemia."},
    {"id": "mchc", "pattern": r"\bmchc\b|corp\w* hb conc|haemoglobin concentration", "category": "blood",
     "what": "How concentrated haemoglobin is inside red cells.",
     "low": "Pale red cells - seen with iron deficiency or thalassaemia trait.", "high": "Can be seen with some red-cell shape disorders."},
    {"id": "mcv", "pattern": r"\bmcv\b|corp\w* vol", "category": "blood",
     "what": "Average size of your red blood cells.",
     "low": "Small red cells (microcytosis) - most often from iron deficiency or thalassaemia trait.",
     "high": "Large red cells - can be from vitamin B12 or folate deficiency, alcohol or thyroid problems."},
    {"id": "mch", "pattern": r"\bmch\b|corp\w* hb", "category": "blood",
     "what": "Amount of haemoglobin in each red cell.",
     "low": "Less haemoglobin per cell - seen with iron deficiency or thalassaemia trait.", "high": "Seen with large red cells (B12/folate deficiency)."},
    {"id": "rdw_cv", "pattern": r"rdw\s*cv|^rdw$", "category": "blood",
     "what": "How much your red cells vary in size.",
     "high": "Red cells of mixed sizes - common with iron deficiency or mixed nutritional deficiency.", "low": "Not significant."},
    {"id": "rdw_sd", "pattern": r"rdw\s*sd", "category": "blood",
     "what": "Variation in red cell size (another measure).", "low": "Usually seen when red cells are uniformly small.",
     "high": "Red cells of mixed sizes."},
    {"id": "mentzer", "pattern": r"mentzer", "category": "blood",
     "what": "MCV divided by RBC count. Helps tell thalassaemia trait (below 13) from iron deficiency (above 13).",
     "bands": [(13, "Below 13 - favours thalassaemia trait"), (None, "13 or above - favours iron deficiency")]},
    {"id": "rdwi", "pattern": r"rdwi", "category": "blood",
     "what": "A calculated index that helps separate thalassaemia trait (below about 220) from iron deficiency.",
     "bands": [(220, "Below 220 - favours thalassaemia trait"), (None, "220 or above - favours iron deficiency")]},
    {"id": "green_king", "pattern": r"green and king|green king", "category": "blood",
     "what": "A calculated index; values below about 65 favour thalassaemia trait over iron deficiency.",
     "bands": [(65, "Below 65 - favours thalassaemia trait"), (None, "65 or above - favours iron deficiency")]},
    {"id": "neut", "pattern": r"neutrophil", "category": "blood",
     "what": "Percentage of neutrophils (fight bacteria).", "high": "Often seen with bacterial infection or stress.", "low": "Can be seen after viral infections."},
    {"id": "lymph", "pattern": r"lymphocyte", "category": "blood",
     "what": "Percentage of lymphocytes (fight viruses).", "high": "Often seen with viral infections.", "low": "Can be seen during acute illness or stress."},
    {"id": "mono", "pattern": r"monocyte", "category": "blood",
     "what": "Percentage of monocytes.", "high": "Can be seen during recovery from infection."},
    {"id": "eos", "pattern": r"eosinophil", "category": "blood",
     "what": "Percentage of eosinophils (allergy cells).", "high": "Seen with allergies, asthma or worm infections."},
    {"id": "baso", "pattern": r"basophil", "category": "blood",
     "what": "Percentage of basophils.", "high": "Rarely significant on its own."},
    {"id": "mpv", "pattern": r"\bmpv\b|mean platelet", "category": "blood",
     "what": "Average size of platelets.", "high": "Larger, younger platelets - usually not significant on its own.",
     "low": "Usually not significant on its own."},
    {"id": "plt", "pattern": r"platelet|\bplt\b", "category": "blood",
     "what": "Platelets help your blood clot.",
     "high": "Can be seen with inflammation, infection or iron deficiency.",
     "low": "Low platelets can cause easy bruising/bleeding; seen with viral fevers like dengue.", "critical": (50, 1000)},


    # ---------------- vitamins
    {"id": "b12", "pattern": r"b\s*12|cobalamin", "category": "vitamins",
     "what": "Vitamin B12 - needed for nerves and red blood cells.",
     "low": "Low B12 can cause tiredness, tingling/numbness, poor memory and anaemia. Common in vegetarians.",
     "high": "Usually due to supplements - rarely significant.",
     "bands": [(200, "Deficient (below 200)"), (300, "Borderline (200-299)"), (None, "Adequate")]},
    {"id": "vitd", "pattern": r"vitamin\s*d|25\s*oh|hydroxy", "category": "vitamins",
     "what": "Vitamin D - needed for strong bones, muscles and immunity.",
     "low": "Low vitamin D can cause tiredness, body/bone pain and weak bones over time. Very common in India.",
     "high": "Too much vitamin D (usually from supplements) can raise calcium.",
     "bands": [(20, "Deficient (below 20)"), (30, "Insufficient (20-29)"), (100, "Sufficient (30-100)"), (None, "Too high (above 100)")]},
    {"id": "iron", "pattern": r"^(serum )?iron$", "category": "vitamins",
     "what": "Iron in the blood.", "low": "Low iron can lead to anaemia.", "high": "Can be from supplements or iron overload."},
    {"id": "ferritin", "pattern": r"ferritin", "category": "vitamins",
     "what": "Your body's iron stores.", "low": "Low iron stores - the earliest sign of iron deficiency.",
     "high": "Can be due to inflammation or iron overload."},

    # ---------------- thyroid
    {"id": "tsh", "pattern": r"\btsh\b|thyroid stimulating", "category": "thyroid",
     "what": "The brain's signal to the thyroid gland. It is the best single thyroid test.",
     "high": "High TSH usually means an underactive thyroid (hypothyroidism) - tiredness, weight gain, feeling cold.",
     "low": "Low TSH usually means an overactive thyroid (hyperthyroidism) - weight loss, palpitations, anxiety.",
     "critical": (0.1, 20)},
    {"id": "t3", "pattern": r"\bt3\b|triiodothyronine|tri iodothyronine", "category": "thyroid",
     "what": "Active thyroid hormone.", "high": "Can be seen with an overactive thyroid.", "low": "Can be seen with underactive thyroid or illness."},
    {"id": "t4", "pattern": r"\bt4\b|thyroxine", "category": "thyroid",
     "what": "Main thyroid hormone.", "high": "Can be seen with an overactive thyroid.", "low": "Can be seen with an underactive thyroid."},
]

for _t in TESTS:
    _t["_re"] = re.compile(_t["pattern"])


def normalise(name: str) -> str:
    s = name.lower().replace("&", " and ")
    s = re.sub(r"[(),.:;\-_*]+", " ", s)
    s = re.sub(r"\s*/\s*", "/", s)
    s = re.sub(r"/", " / ", s)
    return re.sub(r"\s+", " ", s).strip()


def match(name: str, urine: bool = False) -> dict | None:
    n = normalise(name)
    for t in TESTS:
        if t.get("context") == "urine" and not urine:
            continue
        if t["_re"].search(n):
            return t
    return None


def band(entry: dict | None, value: float | None) -> str:
    if not entry or value is None or not entry.get("bands"):
        return ""
    for upper, label in entry["bands"]:
        if upper is None or value < upper:
            return label
    return ""


# --------------------------------------------------------------------------
# Recommendations per body system and direction
# --------------------------------------------------------------------------
RECOMMENDATIONS: dict[str, dict[str, list[str]]] = {
    "diabetes": {
        "diet": ["Cut down sugar, sweets, sugary drinks, fruit juices and refined flour (maida, white bread, biscuits).",
                 "Choose whole grains and millets (jowar, bajra, ragi, oats, brown rice) with dal, vegetables and salad.",
                 "Fill half your plate with vegetables; eat smaller, regular meals and avoid heavy late-night dinners."],
        "lifestyle": ["Walk briskly 30-45 minutes at least 5 days a week; a 10-15 minute walk after meals lowers sugar spikes.",
                      "If you are overweight, losing even 5-7% of body weight clearly improves blood sugar.",
                      "Sleep 7-8 hours and manage stress - poor sleep raises blood sugar."],
        "tests": ["Repeat fasting glucose and HbA1c in 3 months.", "Post-meal (PP) blood sugar test."],
        "doctor": ["See a physician/diabetologist to confirm whether this is prediabetes or diabetes and plan treatment."],
    },
    "heart": {
        "diet": ["Limit fried food, ghee/butter/vanaspati, bakery items, red meat and processed snacks.",
                 "Add soluble fibre: oats, dals, rajma, fruits, vegetables; a handful of nuts (almonds, walnuts) and flax seeds daily.",
                 "Use small amounts of mustard, groundnut or olive oil instead of ghee or palm oil."],
        "lifestyle": ["Aim for 150 minutes of exercise per week - it raises good HDL and lowers triglycerides.",
                      "Do not smoke, and keep alcohol to a minimum."],
        "tests": ["Repeat lipid profile after 9-12 hours of fasting in 3 months."],
        "doctor": ["Discuss your heart risk with a doctor, especially if there is family history of heart disease; medicine may be needed if LDL stays high."],
    },
    "liver": {
        "diet": ["Avoid alcohol until your liver tests are rechecked.",
                 "Cut down fried, oily and sugary foods - they are the main cause of fatty liver."],
        "lifestyle": ["Lose extra weight gradually through diet and exercise.",
                      "Avoid unnecessary painkillers, herbal or bodybuilding supplements without medical advice."],
        "tests": ["Repeat liver function test (LFT) in 3 months.", "Ultrasound of the abdomen if liver enzymes stay high."],
        "doctor": ["Consult a doctor if you have yellow eyes, dark urine, belly pain or if enzymes stay high."],
    },
    "kidney": {
        "diet": ["Drink enough water through the day (unless your doctor has restricted fluids).",
                 "Limit salt, pickles, papad and packaged food; avoid excess protein powders."],
        "lifestyle": ["Avoid frequent use of painkillers (like ibuprofen, diclofenac).", "Keep blood pressure and blood sugar under control."],
        "tests": ["Repeat kidney function test and a urine albumin (microalbumin) test."],
        "doctor": ["See a doctor if creatinine is high or eGFR is low, or if you have swelling of feet or reduced urine."],
    },
    "blood_low": {
        "diet": ["Eat iron-rich foods: green leafy vegetables, beans, chana, jaggery, dates, eggs, fish or meat.",
                 "Take vitamin C foods (lemon, amla, orange, guava) with meals; avoid tea/coffee within an hour of meals."],
        "lifestyle": [],
        "tests": ["Serum ferritin / iron studies to check iron stores.",
                  "Haemoglobin electrophoresis (HPLC) to check for thalassaemia trait."],
        "doctor": ["Do not start iron tablets on your own until iron deficiency is confirmed - iron does not help thalassaemia trait."],
    },
    "blood_infection": {
        "diet": [], "lifestyle": ["Rest and drink plenty of fluids if you have fever or infection symptoms."],
        "tests": ["Repeat complete blood count (CBC) after 2-4 weeks."],
        "doctor": ["See a doctor if you have fever, body ache or other symptoms of infection."],
    },
    "vitd": {
        "diet": ["Include vitamin D sources: egg yolk, fatty fish, mushrooms and fortified milk."],
        "lifestyle": ["Get 15-20 minutes of sunlight on your face and arms (10 am - 3 pm) on most days."],
        "tests": ["Recheck vitamin D after 3 months of treatment."],
        "doctor": ["Ask your doctor about a vitamin D3 supplement and the right dose for you."],
    },
    "b12": {
        "diet": ["Include milk, curd, paneer, eggs or fish; vegetarians often need fortified foods or a supplement."],
        "lifestyle": [], "tests": ["Recheck vitamin B12 after 3 months."],
        "doctor": ["Ask your doctor about a vitamin B12 supplement, especially if you have tingling or tiredness."],
    },
    "thyroid": {
        "diet": [], "lifestyle": [],
        "tests": ["Repeat TSH with free T4 (and thyroid antibodies) in 6-8 weeks."],
        "doctor": ["See a doctor to confirm a thyroid problem before starting any medicine."],
    },
    "inflammation": {
        "diet": [], "lifestyle": ["Rest well and stay hydrated."],
        "tests": ["Repeat CRP after 2-4 weeks."],
        "doctor": ["See a doctor if you have fever, joint pain or any symptom of infection."],
    },
    "urine": {
        "diet": ["Drink 2.5-3 litres of water a day unless restricted by your doctor."],
        "lifestyle": ["Do not hold urine for long periods; maintain good hygiene."],
        "tests": ["Repeat urine routine test; urine culture if you have burning or frequent urination."],
        "doctor": ["See a doctor if you have burning, pain, fever or blood in urine."],
    },
}

GENERAL = {
    "lifestyle": ["Repeat a full body check-up once a year.", "Carry this report when you visit your doctor."],
}


# Derived ratios/indices: shown in the table but ranked after the main tests in "Key findings".
MINOR = {"tc_hdl", "ldl_hdl", "hdl_ldl", "bun_creat", "urea_creat", "ast_alt_ratio", "a_g_ratio", "mentzer", "rdwi",
         "green_king", "mpv", "rdw_sd", "eag", "mchc", "abc", "baso", "lymph", "mono", "eos", "neut", "u_volume"}
CATEGORY_ORDER = ["diabetes", "heart", "liver", "kidney", "blood", "thyroid", "vitamins", "inflammation", "urine", "other"]


def short_band(label: str) -> str:
    """'Diabetes range (6.5% or above)' -> 'Diabetes range'."""
    import re as _re
    return _re.sub(r"\s*\(.*\)$", "", label or "")
