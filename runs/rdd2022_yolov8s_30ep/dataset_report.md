# Dataset report

Source: `/kaggle/working/rdd_staging`  
Converted to: `/kaggle/working/yolo`  
Split seed: 42, validation fraction: 0.15, test fraction: 0.15

## Images per split

| Split | Images |
| --- | --- |
| train | 26863 |
| val | 5761 |
| test | 5761 |

## Images per country

| Country | Train | Val | Test |
| --- | --- | --- | --- |
| China_Drone | 1679 | 361 | 361 |
| China_MotorBike | 1383 | 297 | 297 |
| Czech | 1979 | 425 | 425 |
| India | 5394 | 1156 | 1156 |
| Japan | 7354 | 1576 | 1576 |
| Norway | 5711 | 1225 | 1225 |
| United_States | 3363 | 721 | 721 |

## Boxes per class

| Class | Description | Train boxes | Val boxes | Test boxes |
| --- | --- | --- | --- | --- |
| D00 | Longitudinal crack | 18258 | 3983 | 3775 |
| D10 | Transverse crack | 8248 | 1780 | 1802 |
| D20 | Alligator crack | 7508 | 1531 | 1577 |
| D40 | Pothole | 4484 | 997 | 1063 |

## Conversion notes

- Boxes written to label files: 55006
- Boxes dropped as empty or smaller than the minimum size: 1
- Boxes dropped for an unknown class name: 10705
- Images kept with no boxes (used as background examples): train 10244, val 2202, test 2172
- Problems found while verifying the download:
  - unknown_class: 10705
  - missing_xml: 9035
  - degenerate_box: 1
