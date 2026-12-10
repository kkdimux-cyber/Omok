---
name: content-blender
description: "[콘텐츠] Blender(헤드리스)로 3D 모델링·렌더링·에셋 내보내기를 할 때 사용. 오목판/바둑돌 3D 모델, 썸네일·OG 이미지·아이콘 렌더, GLB/glTF/OBJ/FBX/STL export, .blend 파일 열기·변환, bpy 스크립트 실행이 필요하면 이 스킬을 쓴다. Use for any Blender, bpy, 3D model, 3D render, glTF/GLB asset work. Blender가 없으면 자동 설치한다."
---

# Blender (headless) · 콘텐츠용 스킬

**분류: 콘텐츠용.** 이 스킬은 3D 모델·렌더 같은 결과물 파일만 만든다. 사이트 코드(index.html 등)를 고치거나 커밋·푸시·배포하지 않는다. 결과물을 사이트에 넣는 일은 웹 제작(`web-`) 단계에서 한다.

이 세션은 GUI가 없는 클라우드 컨테이너라 Blender를 **bpy 파이썬 스크립트 + 백그라운드 모드**로 돌린다.
항상 이 스킬 폴더(스킬을 불러올 때 표시되는 "Base directory")에 있는 `blender.sh`를 거쳐 실행한다.
처음 호출 때 Blender가 없으면 apt로 설치(1분 안팎)하고, 이미 있으면 바로 실행한다.
apt를 쓸 수 없는 환경이면 설치가 실패하니, 그때는 사용자에게 Blender를 쓸 수 없다고 알린다.

```bash
S="<이 스킬의 Base directory>/blender.sh"
bash "$S"                                # 설치 확인 + 버전 출력
bash "$S" -P /path/to/scene.py -- OUT_DIR  # 스크립트 실행, -- 뒤는 스크립트 인자
```

래퍼가 붙이는 옵션: `xvfb-run -a blender -b --factory-startup --python-exit-code 1`
(스크립트 에러 시 종료 코드가 1이 되므로 실패를 놓치지 않는다).

## 작업 순서

1. 장면을 만드는 bpy 스크립트를 스크래치패드에 작성한다(저장소에 넣을 필요가 있을 때만 저장소에).
2. `bash "$S" -P script.py -- <출력 폴더>`로 실행한다.
3. 렌더한 PNG는 Read 도구로 직접 열어 눈으로 확인한 뒤 결과를 말한다.
4. 웹에서 쓸 결과물이면 GLB(three.js/model-viewer용)나 PNG/WebP로 내보내고 용량을 알려 준다(단일 HTML 사이트라 가볍게 유지). 결과물 파일을 넘기는 데서 끝내고, 사이트에 넣는 일은 하지 않는다.

## 이 환경에서 확인된 주의점

- **버전은 Ubuntu 패키지 Blender 4.0.2.** download.blender.org는 현재 네트워크 설정에서 막혀 있어 공식 최신 빌드는 받을 수 없다.
- **Cycles는 디노이저 없이 빌드됨** → `scene.cycles.use_denoising = False`를 꼭 넣는다. 안 넣으면 `Build without OpenImageDenoiser` 에러로 렌더가 실패한다. 노이즈는 samples를 올려서 줄인다.
- **CPU만 있다** → `scene.cycles.device = 'CPU'`. 미리보기는 samples 16~32, 최종본은 128 이상.
- **EEVEE/Workbench는 OpenGL이 필요** → 래퍼가 xvfb-run(가상 디스플레이)으로 감싸서 동작한다. blender를 직접 호출하면 libEGL 에러로 abort된다.
- **glTF export는 numpy가 필요** → 래퍼가 `python3-numpy`를 설치한다. Blender는 시스템 Python 3.12(`/usr/bin/python3.12`)를 쓰므로, PATH의 `python3`에 pip로 설치해도 Blender에는 반영되지 않는다. 추가 모듈은 `apt install python3-<모듈>`로 넣는다.

## 최소 템플릿

```python
import bpy, sys, os
out = sys.argv[sys.argv.index("--") + 1]
os.makedirs(out, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene

def mat(name, rgb, rough=0.4):
    m = bpy.data.materials.new(name); m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (*rgb, 1); p.inputs["Roughness"].default_value = rough
    return m

bpy.ops.mesh.primitive_cube_add(location=(0, 0, -0.05)); board = bpy.context.object
board.scale = (4, 4, 0.1); board.data.materials.append(mat("wood", (0.8, 0.55, 0.25), 0.6))
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.18, location=(0, 0, 0.07)); stone = bpy.context.object
stone.scale.z = 0.4; stone.data.materials.append(mat("black", (0.02, 0.02, 0.02), 0.2))

bpy.ops.object.light_add(type='SUN', location=(2, -2, 5)); bpy.context.object.data.energy = 4
bpy.ops.object.camera_add(location=(0, -3.2, 3.2), rotation=(0.78, 0, 0)); sc.camera = bpy.context.object
sc.world = bpy.data.worlds.new("w"); sc.world.use_nodes = True
sc.world.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.9, 0.95, 1)

sc.render.engine = 'CYCLES'; sc.cycles.device = 'CPU'
sc.cycles.samples = 32; sc.cycles.use_denoising = False
sc.render.resolution_x = sc.render.resolution_y = 512
sc.render.film_transparent = False
sc.render.filepath = os.path.join(out, "render.png")
bpy.ops.render.render(write_still=True)
bpy.ops.export_scene.gltf(filepath=os.path.join(out, "scene.glb"))
```

- 빠른 미리보기는 `sc.render.engine = 'BLENDER_EEVEE'`(4.0의 엔진 이름).
- 배경을 투명하게 하려면 `sc.render.film_transparent = True`(PNG RGBA).
- 기존 .blend 파일은 `bash "$S" path/to/file.blend -P script.py`로 열어서 처리한다(파일 경로를 `-P` 앞에 둔다).
