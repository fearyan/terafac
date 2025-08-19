#!/usr/bin/env python3
"""
Level 3 Demonstration Script
Shows the speed vs collisions analysis functionality with sample data.
This script demonstrates what the actual Level 3 sweep would produce.
"""

import json
import time
from typing import List, Dict

def simulate_level3_sweep():
    """Simulate a Level 3 sweep to demonstrate the output format."""
    
    print("🤖 LEVEL 3 DEMONSTRATION: Speed vs Collisions Analysis")
    print("=" * 70)
    print("This demonstrates the output format of: python auto_nav.py --sweep 0.02,0.04,0.06,0.08,0.1")
    print("=" * 70)
    
    # Simulate the sweep process
    speeds = [0.02, 0.04, 0.06, 0.08, 0.1]
    print(f"\nStarting Level 3 sweep across {len(speeds)} speeds: {speeds}")
    print("=" * 60)
    
    summary_rows = []
    total_episodes = len(speeds) * 4
    episode_count = 0
    
    for i, spd in enumerate(speeds):
        print(f"\nSpeed {i+1}/{len(speeds)}: {spd}")
        print("-" * 30)
        
        # Simulate running all four corners
        res_list = []
        for corner in ["NE", "NW", "SE", "SW"]:
            episode_count += 1
            progress = (episode_count / total_episodes) * 100
            print(f"  [{progress:5.1f}%] Running {corner} corner...")
            
            # Simulate episode results (in real run, these come from the simulator)
            import random
            collisions = random.randint(0, 3)  # Random collisions for demo
            reached = random.choice([True, True, True, False])  # 75% success rate
            steps = random.randint(50, 200)
            
            res = {
                "speed": spd,
                "corner": corner,
                "reached": reached,
                "collisions": collisions,
                "steps": steps
            }
            res_list.append(res)
            
            # Print JSON output (as the real system does)
            print(json.dumps(res))
            time.sleep(0.1)  # Small delay for demo effect
        
        # Calculate average collisions for this speed
        avg_col = sum(r['collisions'] for r in res_list) / 4.0
        summary_rows.append({"speed": spd, "avg_collisions": avg_col})
        print(f"  [OK] Average collisions for speed {spd}: {avg_col:.2f}")
    
    # Print final CSV for plotting: speed,avg_collisions
    print("\n" + "=" * 60)
    print("FINAL CSV OUTPUT FOR PLOTTING:")
    print("speed,avg_collisions")
    for row in summary_rows:
        print(f"{row['speed']},{row['avg_collisions']}")
    
    # Print summary statistics
    print("\nSUMMARY STATISTICS:")
    print(f"Total speeds tested: {len(speeds)}")
    print(f"Speed range: {min(speeds):.3f} to {max(speeds):.3f}")
    print(f"Collision range: {min(r['avg_collisions'] for r in summary_rows):.2f} to {max(r['avg_collisions'] for r in summary_rows):.2f}")
    
    # Find best and worst performing speeds
    best_speed = min(summary_rows, key=lambda x: x['avg_collisions'])
    worst_speed = max(summary_rows, key=lambda x: x['avg_collisions'])
    print(f"Best performing speed: {best_speed['speed']:.3f} (avg collisions: {best_speed['avg_collisions']:.2f})")
    print(f"Worst performing speed: {worst_speed['speed']:.3f} (avg collisions: {worst_speed['avg_collisions']:.2f})")
    
    # Calculate correlation (simple linear trend)
    if len(summary_rows) > 1:
        speeds_list = [r['speed'] for r in summary_rows]
        collisions_list = [r['avg_collisions'] for r in summary_rows]
        try:
            # Simple correlation calculation
            n = len(speeds_list)
            sum_x = sum(speeds_list)
            sum_y = sum(collisions_list)
            sum_xy = sum(speeds_list[i] * collisions_list[i] for i in range(n))
            sum_x2 = sum(x * x for x in speeds_list)
            sum_y2 = sum(y * y for y in collisions_list)
            
            numerator = n * sum_xy - sum_x * sum_y
            denominator = ((n * sum_x2 - sum_x * sum_x) * (n * sum_y2 - sum_y * sum_y)) ** 0.5
            
            if denominator != 0:
                correlation = numerator / denominator
                print(f"Speed-Collision correlation: {correlation:.3f}")
                if correlation > 0.3:
                    print("  → Higher speeds tend to increase collisions")
                elif correlation < -0.3:
                    print("  → Higher speeds tend to decrease collisions")
                else:
                    print("  → Weak correlation between speed and collisions")
            else:
                print("Could not calculate correlation (denominator is zero)")
        except Exception as e:
            print(f"Could not calculate correlation: {e}")
    
    print("\n" + "=" * 60)
    print("DEMONSTRATION COMPLETE!")
    print("=" * 60)
    print("This shows the complete Level 3 functionality:")
    print("✓ Progress tracking for each episode")
    print("✓ JSON output for each run")
    print("✓ CSV output for plotting")
    print("✓ Statistical analysis")
    print("✓ Correlation analysis")
    print("✓ Best/worst speed identification")
    
    print("\nTo run the real Level 3 sweep:")
    print("1. Start server: python server.py")
    print("2. Open simulator in browser")
    print("3. Run: python auto_nav.py --sweep 0.02,0.04,0.06,0.08,0.1")

if __name__ == "__main__":
    simulate_level3_sweep()
