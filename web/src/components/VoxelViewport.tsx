import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { Box, Grid3X3, RotateCcw, Sun } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

interface VoxelViewportProps {
  glbUrl: string | null;
  hiddenComponents?: Set<string>;
  selectedComponent?: string | null;
  onSelectComponent?: (name: string | null) => void;
}

const STUDIO_BG = new THREE.Color(0.65, 0.72, 0.78);
const DARK_BG = new THREE.Color("#09090b");

function resolveComponentName(obj: THREE.Object3D, root: THREE.Object3D): string | null {
  let curr: THREE.Object3D | null = obj;
  while (curr && curr !== root) {
    if (typeof curr.userData?.voxel_forge_component === "string") {
      return curr.userData.voxel_forge_component;
    }
    if (curr.parent === root && curr.name) {
      return curr.name;
    }
    curr = curr.parent;
  }
  return null;
}

function findComponentRoot(root: THREE.Object3D, name: string): THREE.Object3D | null {
  let found: THREE.Object3D | null = null;
  root.traverse((obj) => {
    if (found || obj === root) return;
    if (obj.userData?.voxel_forge_component === name || (obj.parent === root && obj.name === name)) {
      found = obj;
    }
  });
  return found;
}

export function VoxelViewport({
  glbUrl,
  hiddenComponents,
  selectedComponent,
  onSelectComponent,
}: VoxelViewportProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [wireframe, setWireframe] = useState(false);
  const [showGrid, setShowGrid] = useState(true);
  const [studioBg, setStudioBg] = useState(true);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [componentCount, setComponentCount] = useState(0);

  const sceneRef = useRef<THREE.Scene | null>(null);
  const modelRootRef = useRef<THREE.Group | null>(null);
  const gridRef = useRef<THREE.GridHelper | null>(null);
  const shadowFloorRef = useRef<THREE.Mesh | null>(null);
  const selectionBoxRef = useRef<THREE.BoxHelper | null>(null);
  const keyLightRef = useRef<THREE.DirectionalLight | null>(null);
  const resetRef = useRef<(() => void) | null>(null);

  // Keep latest callbacks/state accessible inside pointer handlers without re-creating renderer
  const onSelectRef = useRef(onSelectComponent);
  onSelectRef.current = onSelectComponent;
  const selectedRef = useRef(selectedComponent);
  selectedRef.current = selectedComponent;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const scene = new THREE.Scene();
    scene.background = studioBg ? STUDIO_BG.clone() : DARK_BG.clone();
    sceneRef.current = scene;

    const width = container.clientWidth || 640;
    const height = container.clientHeight || 420;
    const camera = new THREE.PerspectiveCamera(38, width / height, 0.05, 500);
    camera.position.set(10, 8, 14);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(width, height);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.AgXToneMapping;
    renderer.toneMappingExposure = 1.0;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const pmrem = new THREE.PMREMGenerator(renderer);
    const envTexture = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environment = envTexture;
    scene.environmentIntensity = 0.55;

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;

    // Match Blender RenderSettings 3-point studio lighting (converted to glTF Y-up)
    const ambient = new THREE.AmbientLight(0xffffff, 0.45);
    scene.add(ambient);

    const keyLight = new THREE.DirectionalLight(0xfff9f2, 2.1);
    keyLight.position.set(6, 18, 12);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.set(2048, 2048);
    keyLight.shadow.bias = -0.0005;
    scene.add(keyLight);
    scene.add(keyLight.target);
    keyLightRef.current = keyLight;

    const fillLight = new THREE.DirectionalLight(0xdce8ff, 1.0);
    fillLight.position.set(-12, 6, 6);
    scene.add(fillLight);

    const rimLight = new THREE.DirectionalLight(0xffffff, 1.6);
    rimLight.position.set(6, 12, -12);
    scene.add(rimLight);

    const grid = new THREE.GridHelper(24, 24, 0x52525b, 0x3f3f46);
    grid.visible = showGrid;
    scene.add(grid);
    gridRef.current = grid;

    const shadowFloor = new THREE.Mesh(
      new THREE.PlaneGeometry(80, 80),
      new THREE.ShadowMaterial({ opacity: 0.24 })
    );
    shadowFloor.rotation.x = -Math.PI / 2;
    shadowFloor.receiveShadow = true;
    scene.add(shadowFloor);
    shadowFloorRef.current = shadowFloor;

    const modelRoot = new THREE.Group();
    scene.add(modelRoot);
    modelRootRef.current = modelRoot;

    // Raycast click-to-select (ignoring orbit drags)
    const raycaster = new THREE.Raycaster();
    const pointerDownPos = new THREE.Vector2();
    const handlePointerDown = (e: PointerEvent) => {
      pointerDownPos.set(e.clientX, e.clientY);
    };
    const handlePointerUp = (e: PointerEvent) => {
      if (pointerDownPos.distanceTo(new THREE.Vector2(e.clientX, e.clientY)) > 5) {
        return;
      }
      const rect = renderer.domElement.getBoundingClientRect();
      const ndc = new THREE.Vector2(
        ((e.clientX - rect.left) / rect.width) * 2 - 1,
        -((e.clientY - rect.top) / rect.height) * 2 + 1
      );
      raycaster.setFromCamera(ndc, camera);
      const hits = raycaster.intersectObjects(modelRoot.children, true).filter((h) => h.object.visible);
      if (hits.length === 0) {
        onSelectRef.current?.(null);
        return;
      }
      const name = resolveComponentName(hits[0].object, modelRoot);
      onSelectRef.current?.(name === selectedRef.current ? null : name);
    };
    renderer.domElement.addEventListener("pointerdown", handlePointerDown);
    renderer.domElement.addEventListener("pointerup", handlePointerUp);

    let frameId = 0;
    const animate = () => {
      frameId = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    const observer = new ResizeObserver(() => {
      if (!container) return;
      const w = container.clientWidth || 640;
      const h = container.clientHeight || 420;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    observer.observe(container);

    resetRef.current = () => {
      const box = new THREE.Box3().setFromObject(modelRoot);
      if (box.isEmpty()) {
        camera.position.set(10, 8, 14);
        controls.target.set(0, 2, 0);
        controls.update();
        return;
      }
      const center = box.getCenter(new THREE.Vector3());
      const size = box.getSize(new THREE.Vector3());
      const extent = Math.max(size.x, size.y, size.z, 1);

      // Match Blender's three-quarter view direction (4, -6, 4) in glTF Y-up: (4, 4, 6)
      const dir = new THREE.Vector3(4, 4, 6).normalize();
      controls.target.copy(center);
      camera.position.copy(center).addScaledVector(dir, extent * 2.2);
      controls.update();

      grid.position.y = box.min.y;
      shadowFloor.position.y = box.min.y - 0.002;
      keyLight.position.set(center.x + extent * 1.2, center.y + extent * 2.6, center.z + extent * 1.8);
      keyLight.target.position.copy(center);
      keyLight.shadow.camera.left = -extent * 1.2;
      keyLight.shadow.camera.right = extent * 1.2;
      keyLight.shadow.camera.top = extent * 1.2;
      keyLight.shadow.camera.bottom = -extent * 1.2;
      keyLight.shadow.camera.near = 0.1;
      keyLight.shadow.camera.far = extent * 10;
      keyLight.shadow.camera.updateProjectionMatrix();
    };

    return () => {
      cancelAnimationFrame(frameId);
      observer.disconnect();
      renderer.domElement.removeEventListener("pointerdown", handlePointerDown);
      renderer.domElement.removeEventListener("pointerup", handlePointerUp);
      controls.dispose();
      envTexture.dispose();
      pmrem.dispose();
      renderer.dispose();
    };
  }, []);

  useEffect(() => {
    if (sceneRef.current) {
      sceneRef.current.background = studioBg ? STUDIO_BG.clone() : DARK_BG.clone();
    }
  }, [studioBg]);

  useEffect(() => {
    if (gridRef.current) {
      gridRef.current.visible = showGrid;
    }
  }, [showGrid]);

  // Load authoritative GLB directly via GLTFLoader
  useEffect(() => {
    const modelRoot = modelRootRef.current;
    if (!modelRoot) return;

    const clearModel = () => {
      while (modelRoot.children.length > 0) {
        const child = modelRoot.children[0];
        child.traverse((obj) => {
          const mesh = obj as THREE.Mesh;
          mesh.geometry?.dispose();
          if (Array.isArray(mesh.material)) {
            mesh.material.forEach((m) => m.dispose());
          } else {
            mesh.material?.dispose();
          }
        });
        modelRoot.remove(child);
      }
    };

    clearModel();
    setComponentCount(0);
    setLoadError(null);

    if (!glbUrl) return;

    let cancelled = false;
    setLoading(true);
    const loader = new GLTFLoader();
    loader.load(
      glbUrl,
      (gltf) => {
        if (cancelled) return;
        const names = new Set<string>();
        gltf.scene.traverse((obj) => {
          const compName = resolveComponentName(obj, gltf.scene);
          if (compName) names.add(compName);

          const mesh = obj as THREE.Mesh;
          if (!mesh.isMesh) return;
          const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
          let hasTransparent = false;
          for (const mat of mats) {
            if (!mat) continue;
            if ("flatShading" in mat) {
              (mat as THREE.MeshStandardMaterial).flatShading = true;
              mat.needsUpdate = true;
            }
            if (mat.transparent || mat.opacity < 1) {
              mat.transparent = true;
              mat.depthWrite = false;
              hasTransparent = true;
            }
          }
          if (hasTransparent) {
            mesh.renderOrder = 1;
            mesh.castShadow = false;
            mesh.receiveShadow = true;
          } else {
            mesh.castShadow = true;
            mesh.receiveShadow = true;
          }
        });

        // Move gltf.scene children directly into modelRoot so parent-relative component lookup works
        while (gltf.scene.children.length > 0) {
          modelRoot.add(gltf.scene.children[0]);
        }
        setComponentCount(names.size);
        setLoading(false);
        resetRef.current?.();
      },
      undefined,
      (err) => {
        if (cancelled) return;
        setLoading(false);
        setLoadError(err instanceof Error ? err.message : "Failed to load GLB preview");
      }
    );

    return () => {
      cancelled = true;
    };
  }, [glbUrl]);

  // Apply component visibility & wireframe without reloading the GLB
  useEffect(() => {
    const modelRoot = modelRootRef.current;
    if (!modelRoot) return;
    modelRoot.traverse((obj) => {
      if (obj === modelRoot) return;
      if (obj.parent === modelRoot) {
        const compName = resolveComponentName(obj, modelRoot);
        obj.visible = !(compName && hiddenComponents?.has(compName));
      }
      const mesh = obj as THREE.Mesh;
      if (mesh.isMesh) {
        const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        for (const mat of mats) {
          if (mat && "wireframe" in mat) {
            (mat as THREE.MeshStandardMaterial).wireframe = wireframe;
          }
        }
      }
    });
  }, [hiddenComponents, wireframe, componentCount]);

  // Selection bounding-box helper
  useEffect(() => {
    const scene = sceneRef.current;
    const modelRoot = modelRootRef.current;
    if (!scene || !modelRoot) return;

    if (selectionBoxRef.current) {
      scene.remove(selectionBoxRef.current);
      selectionBoxRef.current.dispose();
      selectionBoxRef.current = null;
    }

    if (!selectedComponent) return;
    const target = findComponentRoot(modelRoot, selectedComponent);
    if (!target || !target.visible) return;
    const helper = new THREE.BoxHelper(target, 0x22c55e);
    scene.add(helper);
    selectionBoxRef.current = helper;

    return () => {
      if (selectionBoxRef.current) {
        scene.remove(selectionBoxRef.current);
        selectionBoxRef.current.dispose();
        selectionBoxRef.current = null;
      }
    };
  }, [selectedComponent, hiddenComponents, componentCount]);

  return (
    <div className="relative flex flex-col rounded-xl border bg-zinc-950 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 px-3 py-2 bg-zinc-950/90">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <Box className="h-3.5 w-3.5 text-primary" />
          <span className="font-medium text-foreground">GLB Viewport</span>
          {componentCount > 0 && (
            <Badge variant="outline" className="font-mono text-[10px]">
              {componentCount} components
            </Badge>
          )}
          {selectedComponent && (
            <Badge
              variant="success"
              className="font-mono text-[10px] cursor-pointer"
              onClick={() => onSelectComponent?.(null)}
            >
              {selectedComponent} ×
            </Badge>
          )}
        </div>
        <div className="flex items-center gap-3 text-xs">
          <label className="flex items-center gap-1.5 cursor-pointer text-muted-foreground">
            <Sun className="h-3.5 w-3.5" />
            <span>Studio</span>
            <Switch checked={studioBg} onCheckedChange={setStudioBg} />
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer text-muted-foreground">
            <Grid3X3 className="h-3.5 w-3.5" />
            <span>Grid</span>
            <Switch checked={showGrid} onCheckedChange={setShowGrid} />
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer text-muted-foreground">
            <span>Wireframe</span>
            <Switch checked={wireframe} onCheckedChange={setWireframe} />
          </label>
          <Button
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-xs"
            onClick={() => resetRef.current?.()}
          >
            <RotateCcw className="h-3.5 w-3.5 mr-1" />
            Reset
          </Button>
        </div>
      </div>
      <div className="relative h-[440px] w-full">
        <div ref={containerRef} className="h-full w-full" />
        {loading && (
          <div className="absolute inset-0 flex items-center justify-center bg-zinc-950/60 text-xs text-zinc-200 backdrop-blur-[1px]">
            Loading authoritative GLB...
          </div>
        )}
        {loadError && (
          <div className="absolute inset-0 flex items-center justify-center bg-zinc-950/80 px-6 text-center text-xs text-red-400">
            {loadError}
          </div>
        )}
        {!loading && !loadError && !glbUrl && (
          <div className="absolute inset-0 flex items-center justify-center text-xs text-muted-foreground">
            No GLB preview available for this selection.
          </div>
        )}
      </div>
    </div>
  );
}
