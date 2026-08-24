#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generate_report.py

Generates an HTML report of the experiment results, with charts and data tables,
saved to a timestamped results folder.
"""

import os
import json
import time
import numpy as np
from datetime import datetime

# Experiment-results data structure
class ExperimentResult:
    def __init__(self):
        self.scenarios = {}
        
    def add_scenario(self, scenario_name, results):
        self.scenarios[scenario_name] = results

    def to_dict(self):
        return self.scenarios

# Generate the HTML report
def generate_html_report(results, timestamp):
    """
    Generate the HTML report
    results: experiment-results dictionary
    timestamp: timestamp string
    """
    
    html_template = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>PFDM-CMOEA Experiment Results Report</title>
    <link href="https://cdn.jsdelivr.net/npm/antd@5.12.8/dist/reset.css" rel="stylesheet">
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.4.3/dist/echarts.min.js"></script>
    <style>
        body {{
            font-family: Arial, sans-serif;
            margin: 20px;
            background-color: #f5f5f5;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            background-color: white;
            padding: 30px;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
        }}
        h1 {{
            color: #1890ff;
            text-align: center;
            margin-bottom: 40px;
        }}
        h2 {{
            color: #333;
            margin-top: 40px;
            margin-bottom: 20px;
            border-bottom: 2px solid #f0f0f0;
            padding-bottom: 10px;
        }}
        h3 {{
            color: #666;
            margin-top: 25px;
            margin-bottom: 15px;
        }}
        .scenario-section {{
            margin-bottom: 50px;
        }}
        .region-card {{
            background-color: #f9f9f9;
            border-radius: 6px;
            padding: 20px;
            margin-bottom: 20px;
        }}
        .chart-container {{
            width: 100%;
            height: 400px;
            margin: 20px 0;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 20px 0;
        }}
        th, td {{
            border: 1px solid #e8e8e8;
            padding: 12px;
            text-align: center;
        }}
        th {{
            background-color: #fafafa;
            font-weight: bold;
        }}
        .metrics-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin: 20px 0;
        }}
        .metric-card {{
            background-color: #f0f5ff;
            border-radius: 6px;
            padding: 15px;
            text-align: center;
        }}
        .metric-value {{
            font-size: 24px;
            font-weight: bold;
            color: #1890ff;
        }}
        .metric-label {{
            font-size: 14px;
            color: #666;
            margin-top: 5px;
        }}
        .timestamp {{
            text-align: right;
            color: #999;
            font-size: 14px;
            margin-top: 20px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>PFDM-CMOEA Experiment Results Report</h1>
        
        {content}
        
        <div class="timestamp">
            Generated: {timestamp}
        </div>
    </div>
    
    <script>
        // Initialize all charts
        document.addEventListener('DOMContentLoaded', function() {{
            {chart_scripts}
        }});
    </script>
</body>
</html>
    """
    
    content = ""
    chart_scripts = ""
    chart_id = 0
    
    for scenario_name, scenario_data in results.items():
        content += f"<div class='scenario-section'>"
        content += f"<h2>Scenario: {scenario_name}</h2>"
        
        # Overall metrics
        if 'average' in scenario_data:
            avg_data = scenario_data['average']
            content += f"<h3>Overall Metrics</h3>"
            content += "<div class='metrics-grid'>"
            content += f"<div class='metric-card'><div class='metric-value'>{avg_data['hv_mean']:.6f}</div><div class='metric-label'>Mean HV</div></div>"
            content += f"<div class='metric-card'><div class='metric-value'>{avg_data['hv_std']:.6f}</div><div class='metric-label'>HV std</div></div>"
            content += f"<div class='metric-card'><div class='metric-value'>{avg_data['feasible_ratio_mean']:.4f}</div><div class='metric-label'>Mean feasibility ratio</div></div>"
            content += f"<div class='metric-card'><div class='metric-value'>{avg_data['feasible_ratio_std']:.4f}</div><div class='metric-label'>Feasibility ratio std</div></div>"
            content += "</div>"
        
        # Per-region data
        if 'regions' in scenario_data:
            for region_id, region_data in scenario_data['regions'].items():
                content += f"<div class='region-card'>"
                content += f"<h3>Region {region_id}</h3>"
                
                # Region metrics
                content += "<div class='metrics-grid'>"
                content += f"<div class='metric-card'><div class='metric-value'>{region_data['hv_mean']:.6f}</div><div class='metric-label'>HV mean</div></div>"
                content += f"<div class='metric-card'><div class='metric-value'>{region_data['hv_std']:.6f}</div><div class='metric-label'>HV std</div></div>"
                content += f"<div class='metric-card'><div class='metric-value'>{region_data['delay_mean']:.4f}</div><div class='metric-label'>Delay mean</div></div>"
                content += f"<div class='metric-card'><div class='metric-value'>{region_data['energy_mean']:.6f}</div><div class='metric-label'>Energy mean</div></div>"
                content += f"<div class='metric-card'><div class='metric-value'>{region_data['risk_mean']:.4f}</div><div class='metric-label'>Risk mean</div></div>"
                content += f"<div class='metric-card'><div class='metric-value'>{region_data['front_size']}</div><div class='metric-label'>Front size</div></div>"
                content += "</div>"
                
                # Performance-metric chart
                chart_id += 1
                chart_div = f"chart_{chart_id}"
                content += f"<div id='{chart_div}' class='chart-container'></div>"
                
                chart_scripts += f""
                chart_scripts += f"var chart{chart_id} = echarts.init(document.getElementById('{chart_div}'));"
                chart_scripts += f"chart{chart_id}.setOption({{"
                chart_scripts += f"    title: {{ text: 'Region {region_id} Metrics', left: 'center' }},"
                chart_scripts += f"    tooltip: {{ trigger: 'axis' }},"
                chart_scripts += f"    legend: {{ data: ['Mean', 'Std'], bottom: 0 }},"
                chart_scripts += f"    xAxis: {{"
                chart_scripts += f"        type: 'category',"
                chart_scripts += f"        data: ['HV', 'Delay', 'Energy', 'Risk']"
                chart_scripts += f"    }},"
                chart_scripts += f"    yAxis: {{ type: 'value' }},"
                chart_scripts += f"    series: ["
                chart_scripts += f"        {{"
                chart_scripts += f"            name: 'Mean',"
                chart_scripts += f"            type: 'bar',"
                chart_scripts += f"            data: [{region_data['hv_mean']:.6f}, {region_data['delay_mean']:.4f}, {region_data['energy_mean']:.6f}, {region_data['risk_mean']:.4f}],"
                chart_scripts += f"            itemStyle: {{ color: '#1890ff' }}"
                chart_scripts += f"        }},"
                chart_scripts += f"        {{"
                chart_scripts += f"            name: 'Std',"
                chart_scripts += f"            type: 'bar',"
                chart_scripts += f"            data: [{region_data['hv_std']:.6f}, {region_data['delay_std']:.4f}, {region_data['energy_std']:.6f}, {region_data['risk_std']:.4f}],"
                chart_scripts += f"            itemStyle: {{ color: '#ff4d4f' }}"
                chart_scripts += f"        }}"
                chart_scripts += f"    ]"
                chart_scripts += f"}});"
                chart_scripts += f"window.addEventListener('resize', function() {{ chart{chart_id}.resize(); }});"
                chart_scripts += f""
                
                content += "</div>"
        
        # Algorithm comparison (if present)
        if 'baselines' in scenario_data:
            content += f"<h3>Algorithm Comparison</h3>"
            content += "<table>"
            content += "<tr><th>Algorithm</th><th>Mean HV</th><th>HV std</th><th>Mean feasibility</th><th>Feasibility std</th><th>Mean runtime</th><th>Runtime std</th></tr>"
            
            for algo_name, algo_data in scenario_data['baselines'].items():
                content += f"<tr>"
                content += f"<td>{algo_name}</td>"
                content += f"<td>{algo_data['avg_hv']:.6f}</td>"
                content += f"<td>{algo_data['hv_std']:.6f}</td>"
                content += f"<td>{algo_data['avg_feasible_ratio']:.6f}</td>"
                content += f"<td>{algo_data['feasible_ratio_std']:.6f}</td>"
                content += f"<td>{algo_data['runtime']:.2f}s</td>"
                content += f"<td>{algo_data['runtime_std']:.2f}s</td>"
                content += "</tr>"
            
            content += "</table>"
            
            # Algorithm-comparison chart
            chart_id += 1
            chart_div = f"chart_{chart_id}"
            content += f"<div id='{chart_div}' class='chart-container'></div>"
            
            algo_names = list(scenario_data['baselines'].keys())
            hv_means = [scenario_data['baselines'][algo]['avg_hv'] for algo in algo_names]
            hv_stds = [scenario_data['baselines'][algo]['hv_std'] for algo in algo_names]
            
            chart_scripts += f""
            chart_scripts += f"var chart{chart_id} = echarts.init(document.getElementById('{chart_div}'));"
            chart_scripts += f"chart{chart_id}.setOption({{"
            chart_scripts += f"    title: {{ text: 'Algorithm HV Comparison', left: 'center' }},"
            chart_scripts += f"    tooltip: {{ trigger: 'axis' }},"
            chart_scripts += f"    legend: {{ data: ['HV mean', 'HV std'], bottom: 0 }},"
            chart_scripts += f"    xAxis: {{"
            chart_scripts += f"        type: 'category',"
            chart_scripts += f"        data: {json.dumps(algo_names)}"
            chart_scripts += f"    }},"
            chart_scripts += f"    yAxis: {{ type: 'value' }},"
            chart_scripts += f"    series: ["
            chart_scripts += f"        {{"
            chart_scripts += f"            name: 'HV mean',"
            chart_scripts += f"            type: 'bar',"
            chart_scripts += f"            data: {hv_means},"
            chart_scripts += f"            itemStyle: {{ color: '#52c41a' }}"
            chart_scripts += f"        }},"
            chart_scripts += f"        {{"
            chart_scripts += f"            name: 'HV std',"
            chart_scripts += f"            type: 'bar',"
            chart_scripts += f"            data: {hv_stds},"
            chart_scripts += f"            itemStyle: {{ color: '#faad14' }}"
            chart_scripts += f"        }}"
            chart_scripts += f"    ]"
            chart_scripts += f"}});"
            chart_scripts += f"window.addEventListener('resize', function() {{ chart{chart_id}.resize(); }});"
            chart_scripts += f""
        
        content += "</div>"
    
    html_content = html_template.format(
        content=content,
        chart_scripts=chart_scripts,
        timestamp=timestamp
    )
    
    return html_content

# Save results to files
def save_results(results, timestamp):
    """
    Save experiment results to files
    results: experiment-results dictionary
    timestamp: timestamp string (auto-generated if None)
    """
    # Auto-generate the timestamp
    if timestamp is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Create the results folder
    results_dir = f"results_{timestamp}"
    os.makedirs(results_dir, exist_ok=True)
    
    # Save the JSON results
    json_path = os.path.join(results_dir, "results.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    
    # Generate the HTML report
    html_content = generate_html_report(results, timestamp)
    html_path = os.path.join(results_dir, "report.html")
    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(html_content)
    
    print(f"Experiment results saved to: {results_dir}")
    print(f"HTML report: {html_path}")
    
    return results_dir

# Example: obtain experiment results from the main script
def get_experiment_results():
    """
    Obtain experiment results from the main script.
    Adjust this to match the actual experiment-results structure.
    """
    # Example data structure
    results = {
        "medium": {
            "average": {
                "hv_mean": 0.359548,
                "hv_std": 0.055971,
                "feasible_ratio_mean": 1.0000,
                "feasible_ratio_std": 0.0000
            },
            "regions": {
                "0": {
                    "hv_mean": 0.402969,
                    "hv_std": 0.081228,
                    "delay_mean": 35.4633,
                    "delay_std": 0.6193,
                    "energy_mean": 0.001757,
                    "energy_std": 0.000135,
                    "risk_mean": 0.0000,
                    "risk_std": 0.0000,
                    "front_size": 27
                },
                "1": {
                    "hv_mean": 0.263360,
                    "hv_std": 0.044614,
                    "delay_mean": 34.4515,
                    "delay_std": 1.0198,
                    "energy_mean": 0.001820,
                    "energy_std": 0.000175,
                    "risk_mean": 0.0000,
                    "risk_std": 0.0000,
                    "front_size": 23
                },
                "2": {
                    "hv_mean": 0.386689,
                    "hv_std": 0.025081,
                    "delay_mean": 34.4949,
                    "delay_std": 0.5790,
                    "energy_mean": 0.002068,
                    "energy_std": 0.000184,
                    "risk_mean": 0.0000,
                    "risk_std": 0.0000,
                    "front_size": 26
                },
                "3": {
                    "hv_mean": 0.385175,
                    "hv_std": 0.057259,
                    "delay_mean": 36.1638,
                    "delay_std": 0.7609,
                    "energy_mean": 0.001506,
                    "energy_std": 0.000127,
                    "risk_mean": 0.0000,
                    "risk_std": 0.0000,
                    "front_size": 21
                }
            },
            "baselines": {
                "PFDM-CMOEA": {
                    "avg_hv": 0.3595,
                    "hv_std": 0.0560,
                    "avg_feasible_ratio": 1.0000,
                    "feasible_ratio_std": 0.0000,
                    "runtime": 70.0,
                    "runtime_std": 5.0
                },
                "IndependentEA": {
                    "avg_hv": 0.3210,
                    "hv_std": 0.0610,
                    "avg_feasible_ratio": 0.9500,
                    "feasible_ratio_std": 0.0200,
                    "runtime": 65.0,
                    "runtime_std": 4.5
                }
            }
        },
        "high_heterogeneity": {
            "average": {
                "hv_mean": 0.205016,
                "hv_std": 0.289937,
                "feasible_ratio_mean": 0.3333,
                "feasible_ratio_std": 0.4714
            },
            "regions": {
                "0": {
                    "hv_mean": 0.615049,
                    "hv_std": 0.025486,
                    "delay_mean": 30.7164,
                    "delay_std": 2.2118,
                    "energy_mean": 0.001718,
                    "energy_std": 0.000257,
                    "risk_mean": 0.0000,
                    "risk_std": 0.0000,
                    "front_size": 29
                },
                "1": {
                    "hv_mean": 0.000000,
                    "hv_std": 0.000000,
                    "delay_mean": 0.0,
                    "delay_std": 0.0,
                    "energy_mean": 0.0,
                    "energy_std": 0.0,
                    "risk_mean": 0.0,
                    "risk_std": 0.0,
                    "front_size": 0
                },
                "2": {
                    "hv_mean": 0.000000,
                    "hv_std": 0.000000,
                    "delay_mean": 0.0,
                    "delay_std": 0.0,
                    "energy_mean": 0.0,
                    "energy_std": 0.0,
                    "risk_mean": 0.0,
                    "risk_std": 0.0,
                    "front_size": 0
                }
            }
        }
    }
    
    return results

if __name__ == "__main__":
    # Get the current timestamp
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Obtain the experiment results
    results = get_experiment_results()
    
    # Save the results
    save_results(results, timestamp)
