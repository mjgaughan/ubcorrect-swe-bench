import os
import pprint
import re
import traceback
from litellm import completion
from src.config import OPENAI_API_KEY
from src.instance_logger import InstanceLogger

os.environ["OPENAI_API_KEY"] = OPENAI_API_KEY

"""
This LLM judge is largely derived from the approach used in PatchDiff (Wang, Pradel, Liu)

While we have made augmentations to the original approach to focus on MIRI UB testing, the base functionality is from their 
tool. A full citation of their work is included in our paper and can be found below: 

You Wang, Michael Pradel, and Zhongxin Liu. 2026. Are “Solved Issues” in
SWE-bench Really Solved Correctly? An Empirical Study. In 2026 IEEE/ACM
48th International Conference on Software Engineering (ICSE ’26), April 12–
18, 2026, Rio de Janeiro, Brazil. ACM, New York, NY, USA, 13 pages. https:
//doi.org/10.1145/3744916.3764576

"""