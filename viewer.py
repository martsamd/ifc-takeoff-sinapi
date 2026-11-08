"""viewer.py — gera o visualizador 3D (HTML) a partir da malha extraída do IFC."""
import json
from pathlib import Path

AQUI = Path(__file__).parent
malha = json.loads((AQUI / "malha.json").read_text(encoding="utf-8"))

CORES = {"IfcWall": "#d8cfc0", "IfcSlab": "#9aa3ab", "IfcColumn": "#c9743a",
         "IfcBeam": "#b8804a"}

html = """<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;height:100%;overflow:hidden;background:#eef1f4;
font-family:'Segoe UI',Arial,sans-serif} #hud{position:fixed;left:18px;top:16px;
font-size:12px;color:#33404d;line-height:1.5} #hud b{font-size:15px;color:#1f3b57}
</style></head><body>
<div id="hud"><b>Casa teste — 10 × 8 m</b><br>pé-direito 2,80 m · laje 12 cm ·
pilar 20×30 cm<br><span id="info"></span></div>
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>
<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const MALHA = __DADOS__;
const CORES = __CORES__;

const cena = new THREE.Scene();
cena.background = new THREE.Color('#eef1f4');

const renderer = new THREE.WebGLRenderer({antialias:true, preserveDrawingBuffer:true});
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setPixelRatio(2);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
document.body.appendChild(renderer.domElement);

const camera = new THREE.PerspectiveCamera(34, window.innerWidth/window.innerHeight, 0.5, 500);
const controle = new OrbitControls(camera, renderer.domElement);
controle.enableDamping = true;

cena.add(new THREE.AmbientLight(0xffffff, 0.85));
const sol = new THREE.DirectionalLight(0xfff3e0, 1.9);
sol.position.set(14, 22, 10);
sol.castShadow = true;
sol.shadow.mapSize.set(2048, 2048);
sol.shadow.camera.left = -20; sol.shadow.camera.right = 20;
sol.shadow.camera.top = 20; sol.shadow.camera.bottom = -20;
cena.add(sol);
const contraluz = new THREE.DirectionalLight(0xdce8f5, 0.5);
contraluz.position.set(-12, 8, -10);
cena.add(contraluz);

// piso
const piso = new THREE.Mesh(new THREE.PlaneGeometry(60, 60),
  new THREE.MeshStandardMaterial({color:'#dfe4e8', roughness:1}));
piso.rotation.x = -Math.PI/2; piso.position.y = -0.125; piso.receiveShadow = true;
cena.add(piso);
const grade = new THREE.GridHelper(60, 60, 0xc3ccd4, 0xd6dde3);
grade.position.y = -0.124;
cena.add(grade);

let tris = 0;
const grupo = new THREE.Group();
cena.add(grupo);
for (const el of MALHA) {
  const pos = [];
  for (const v of el.verts) pos.push(v[0], v[1], v[2]);
  const idx = [];
  for (const fc of el.faces) idx.push(fc[0], fc[1], fc[2]);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  const cor = CORES[el.tipo] || '#cccccc';
  const mat = new THREE.MeshStandardMaterial({color:cor, roughness:0.72, metalness:0.02,
    flatShading:false, side:THREE.DoubleSide});
  const malha = new THREE.Mesh(geo, mat);
  malha.castShadow = true; malha.receiveShadow = true;
  grupo.add(malha);
  const arestas = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 25),
    new THREE.LineBasicMaterial({color:0x5b6a78, transparent:true, opacity:0.55}));
  grupo.add(arestas);
  tris += idx.length/3;
}
// enquadramento automático pela caixa envolvente de tudo que foi desenhado
const caixa = new THREE.Box3().setFromObject(grupo);
if (caixa.isEmpty()) caixa.set(new THREE.Vector3(0,0,0), new THREE.Vector3(10,3,8));
const centro = caixa.getCenter(new THREE.Vector3());
const tamanho = caixa.getSize(new THREE.Vector3());
const raio = Math.max(tamanho.x, tamanho.y, tamanho.z) * 0.5;
const dist = raio / Math.tan(THREE.MathUtils.degToRad(34/2)) * 1.55;
controle.target.copy(centro);
camera.position.copy(centro).add(new THREE.Vector3(0.62, 0.95, 0.72).normalize()
  .multiplyScalar(dist));
camera.near = dist/100; camera.far = dist*20; camera.updateProjectionMatrix();
controle.update();

document.getElementById('info').textContent =
  MALHA.length + ' elementos · ' + tris + ' triângulos · dados lidos do arquivo IFC';

function animar(){ requestAnimationFrame(animar); controle.update();
  renderer.render(cena, camera); }
animar();
window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth/window.innerHeight; camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight); });
</script></body></html>"""

html = html.replace("__DADOS__", json.dumps(malha)).replace("__CORES__", json.dumps(CORES))
saida = AQUI / "casa_3d.html"
saida.write_text(html, encoding="utf-8")
print("gerado:", saida, len(html) // 1024, "KB")
