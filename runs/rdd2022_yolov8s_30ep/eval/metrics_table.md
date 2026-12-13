# Evaluation results

Weights: `/kaggle/working/repo/runs/train/road_damage/weights/best.pt`  
Data: `/kaggle/working/yolo/data.yaml` (split: test)  
Image size: 640 px, confidence threshold: 0.001, NMS IoU threshold: 0.6  
Generated: 2026-12-12T03:10:43+00:00

## Overall

| Metric | Value |
| --- | --- |
| Precision | 0.6182 |
| Recall | 0.5368 |
| F1-score | 0.5746 |
| mAP@0.5 | 0.5682 |
| mAP@0.5:0.95 | 0.2838 |

## Per class

| Class | Description | Precision | Recall | F1 | mAP@0.5 | mAP@0.5:0.95 |
| --- | --- | --- | --- | --- | --- | --- |
| D00 | Longitudinal crack | 0.6391 | 0.5656 | 0.6001 | 0.5961 | 0.3228 |
| D10 | Transverse crack | 0.5990 | 0.5388 | 0.5673 | 0.5550 | 0.2603 |
| D20 | Alligator crack | 0.6513 | 0.6278 | 0.6393 | 0.6641 | 0.3558 |
| D40 | Pothole | 0.5834 | 0.4149 | 0.4849 | 0.4578 | 0.1963 |
