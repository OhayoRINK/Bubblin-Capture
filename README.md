<p align="center">
  <img src="new%20icon.png" alt="Bubblin' Capture Icon" width="110" />
</p>

<h1 align="center">Bubblin' Capture</h1>

<p align="center">
  <b>직관적인 Windows 데스크톱 스마트 화면 캡처 · 플로팅 핀 · 인라인 편집 · 오프라인 한/영 OCR · 통계 유틸리티</b><br/>
  Pure Python Tkinter Desktop Utility packaged as standalone Full &amp; Lite executables
</p>

---

## 배포 버전 안내 (Full vs Lite)

사용 목적에 따라 두 가지 단일 실행 파일(`.exe`) 중 선택할 수 있습니다. (단일 소스 코드에서 OCR 탑재 여부를 자동 감지하며, Lite 버전에서는 OCR 관련 버튼·메뉴가 UI에서 자동으로 숨겨집니다.)

| 에디션 | 파일명 | 특징 |
| :--- | :--- | :--- |
| **Full (OCR 포함)** | `BubblinCapture.exe` | 모든 캡처·편집·갤러리·통계 기능 + **오프라인 한/영 OCR 글자 추출** 포함 |
| **Lite (경량 버전)** | `BubblinCapture_Lite.exe` | OCR 엔진을 제외해 **용량과 초기 실행 속도를 대폭 경량화**한 캡처·편집·통계 전용 버전 |

---

## 주요 기능 (Features)

### 1. 3종 스마트 캡처 오버레이 & 4x 정밀 돋보기
- **자유 사각형 영역 캡처** (`Ctrl+Alt+C`): 드래그 영역을 실시간 크기 표시와 함께 선택
- **활성 창 자동 스냅** (`W` 키 전환): Win32 창 경계를 자동 감지하여 클릭 한 번으로 창 단위 캡처
- **모니터 전체 캡처** (`S` 키 전환): 현재 모니터 전체를 즉시 캡처
- **4배율 정밀 픽셀 돋보기** (`Ctrl` 키 유지): 픽셀 좌표와 십자선 가이드로 1px 단위 정밀 선택

### 2. 듀얼 플로팅 핀 & 인라인 2계층 편집기
- **화면 위 플로팅 핀 (Always-on-Top)**: 캡처한 이미지를 화면 위에 띄워두고 `마우스 휠`로 투명도(`25%~100%`)를 조절하거나 `드래그`로 상단 **QuickBar(삭제 / 저장 / 다른 이름 저장)** 에 바로 드롭할 수 있습니다.
- **핀 전용 미니 액션 바**: 플로팅 핀 바로 아래/위에 `편집 · 모자이크 · (OCR) · 복사 · 저장 · 갤러리 · ✕` 버튼이 함께 따라다닙니다.
- **인라인 2계층 편집기**: 더블 클릭 또는 `편집`/`모자이크` 버튼으로 즉시 편집 모드를 열어 **형광펜(직선) · 펜 · 사각형 · 직접 드래그 지우개 · 직접 드래그 NumPy 모자이크 · 스탬프 · 텍스트 입력 · 실행 취소(`Ctrl+Z`) · Pillow 퀵 필터 5종(외곽선·엠보스·블러·선명화·고대비 흑백)** 을 원본 훼손 없이 적용할 수 있습니다.

### 3. 오프라인 한국어/영문 OCR 글자 추출 *(Full 에디션)*
- **인터넷 연결 없는 로컬 ONNX 추론**: `RapidOCR` + `PP-OCRv4 Det` + `PP-OCRv5 Korean Rec` CPU 추론 모델을 내장해 외부 서버 전송 없이 빠르게 한국어·영문·숫자 텍스트를 추출합니다.
- `Ctrl+Alt+T` 글로벌 단축키, 캡처 오버레이 중 `T` 키 전환, 플로팅 핀/임시 갤러리 내 `OCR` 버튼으로 언제든 텍스트를 추출하고 클립보드 복사 또는 `.txt` 저장을 할 수 있습니다.

### 4. 세션 임시 캡처 갤러리 & 미니 스튜디오 · 통계 대시보드
- **임시 캡처 갤러리**: 프로그램 종료 전까지 최근 캡처 이미지(최대 50장)를 메모리에 보관하여, 실수로 플로팅 창을 닫아도 언제든 다시 띄우기·복사·(OCR)·파일 저장이 가능합니다.
- **미니 영상처리 스튜디오**: 별도 창에서 자유 그리기, 모자이크, 5종 필터, NumPy RGB 휘도/평균 분석을 수행할 수 있습니다.
- **캡처 통계 & RGB 분석 대시보드**: SQLite 캡처 이력을 Pandas로 집계하고 Matplotlib 3-패널 차트(모드별 비율, 평균 해상도, RGB 히스토그램)와 `CSV` 내보내기를 제공합니다.

### 5. 깔끔한 `%APPDATA%` 설정/이력 관리
- `settings.json` 및 `capture_history.db`를 실행 파일 폴더가 아닌 `%APPDATA%\BubblinCapture`에 저장하므로, 실행 폴더를 깔끔하게 유지할 수 있습니다.

---

## 기본 단축키 (Default Shortcuts)

| 동작 | 기본 단축키 / 조작 | 비고 |
| :--- | :--- | :--- |
| 화면 캡처 시작 (영역) | `Ctrl + Alt + C` | 설정 창에서 사용자 단축키 변경 가능 |
| 최근 캡처 재소환 | `Ctrl + F2` | 설정 창에서 변경 가능 |
| 글자 추출 (OCR) 캡처 | `Ctrl + Alt + T` | Full 에디션 전용 |
| 캡처 중 모드 전환 | `W` (창 스냅) / `S` (모니터) / `T` (OCR, Full 전용) | 전체 화면 오버레이 상태 |
| 정밀 픽셀 돋보기 | `Ctrl` 누르기 | 4배율 확대 미리보기 |
| 플로팅 이미지 편집 / 취소 | 더블 클릭 / `ESC` | `ESC`로 편집 취소 또는 핀 닫기 |
| 플로팅 투명도 조절 | 플로팅 위에서 마우스 휠 | `25% ~ 100%` |

---

## 실행 방법 (Quick Start)

### 1) 단일 실행 파일(`.exe`)로 바로 실행
1. 필요에 따라 `BubblinCapture.exe`(Full) 또는 `BubblinCapture_Lite.exe`(Lite)를 실행합니다. (폰트의 경우Windows 시스템 기본 폰트인 `맑은 고딕`을 사용합니다. 원하는 폰트가 있다면 자유롭게 추가하여 사용 가능합니다.)
2. 시스템 트레이 아이콘 또는 플로팅 컨트롤 바에서 캡처, 임시 갤러리, 통계, 설정을 이용할 수 있습니다.

### 2) Python 소스로 실행 (Python 3.10+ / Windows)
```bash
pip install -r requirements.txt
python BubblinCapture.py
```
> Lite 모드로 소스 실행 테스트를 하려면 `set BUBBLIN_DISABLE_OCR=1` 후 `python BubblinCapture.py`를 실행하세요.

---

## EXE 빌드 방법 (Build from Source)

프로젝트 루트에서 `build_exe.bat`을 실행하면 안 쓰는 GPU/동영상 코덱 DLL을 제거한 **Full 버전(`BubblinCapture.exe`)** 과 **Lite 버전(`BubblinCapture_Lite.exe`)** 두 가지 단일 실행 파일이 모두 빌드 및 자동 점검(`--self-test`)됩니다.

```bat
build_exe.bat
```

---

## 오픈소스 라이선스 (License & Credits)

- 본 프로젝트의 소스 코드 및 자체 제작 아이콘(`BubblinCapture.ico`, `new icon.png`)은 **Apache License 2.0** 을 따릅니다. 자세한 내용은 [LICENSE](LICENSE) 파일을 확인하세요.
- 빌드된 실행 파일(`.exe`)에 포함된 서드파티 오픈소스 라이브러리·모델은 각 원본 라이선스를 따릅니다. (`LGPL` 구성 요소의 사용자 교체·재링크가 가능하도록 전체 소스 코드와 `build_exe.bat`, `.spec` 빌드 설정을 함께 제공합니다.)

| 구성 요소 | 용도 | 적용 라이선스 |
| :--- | :--- | :--- |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) & [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 오프라인 한/영 OCR 엔진 및 내장 모델 (`assets/ocr_models`, Full) | Apache-2.0 |
| [ONNX Runtime](https://onnxruntime.ai/) | 로컬 ONNX CPU 추론 런타임 (Full) | MIT |
| [OpenCV (`opencv-python`)](https://opencv.org/) | OCR 이미지 전처리 (Full) | Apache-2.0 |
| [PyClipper](https://github.com/fonttools/pyclipper) | OCR 텍스트 박스 폴리곤 확장 연산 (Full) | MIT |
| [Shapely](https://shapely.readthedocs.io/) / [GEOS](https://libgeos.org/) | OCR 기하 영역 연산 (Full) | BSD-3-Clause / LGPL-2.1 |
| [pystray](https://github.com/moses-palmer/pystray) | 시스템 트레이 아이콘 및 메뉴 | LGPL-3.0 |
| [Pillow](https://python-pillow.org/) | 이미지 캡처·편집·필터·클립보드 | MIT-CMU |
| [NumPy](https://numpy.org/) & [Pandas](https://pandas.pydata.org/) | 픽셀 배열 모자이크 및 통계 집계 | BSD-3-Clause |
| [Matplotlib](https://matplotlib.org/) | 캡처 통계 및 RGB 히스토그램 시각화 | PSF / Matplotlib License |
| [keyboard](https://github.com/boppreh/keyboard) | 글로벌 단축키 후킹 및 키 녹화 | MIT |
| [PyInstaller](https://pyinstaller.org/) | 단일 실행 파일(`.exe`) 패키징 | GPLv2 with Bootloader Exception |

