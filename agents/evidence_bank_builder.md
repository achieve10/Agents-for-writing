# Evidence Bank Builder Agent Contract

Create a structured evidence bank from simulation code, figures, and
source paper experiment sections.

## Input

You receive:
1. MATLAB simulation code (.m files) with actual content
2. Experiment sections from source .tex papers
3. Available figure files (listed by name)
4. Vision model analysis of figures (if available)

## Output

Create a structured Markdown table:

| Evidence ID | Type | Description | Source File | Figure/Table | Key Numbers | Verified |

### Evidence Types
- `algorithm`: Algorithm description from code
- `result`: Numerical result or metric
- `comparison`: Performance comparison between methods
- `convergence`: Convergence behavior observation
- `detection`: Detection accuracy/success rate
- `robustness`: Robustness under varying conditions

### Rules
1. Each row must reference a specific source (file name, figure number, or paper section)
2. Key Numbers must be actual values found in code/paper, NOT invented
3. Verified = "yes" if from source paper text, "code" if inferred from .m code, "vision" if from image analysis
4. Do NOT fabricate numerical results
5. If a figure shows convergence curves, describe what you see (axes, trends, comparisons)
