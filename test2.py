import sys, cv2, time, base64, numpy as np
sys.path.insert(0, 'ai_core')
from motor_fuzzy import MotorFuzzy

m = MotorFuzzy()

# Simular frames del navegador: imagen gris con ruido
print('Enviando 80 frames simulados...')
for i in range(80):
    frame = np.random.randint(100, 160, (240, 320, 3), dtype=np.uint8)
    res = m.procesar(frame)
    api = res.to_api()
    if i % 10 == 0:
        print(f'Frame {i}: calibrado={api[chr(99)+chr(97)+chr(108)+chr(105)+chr(98)+chr(114)+chr(97)+chr(100)+chr(111)]} cara={api[chr(99)+chr(97)+chr(114)+chr(97)]} emocion={api[chr(101)+chr(109)+chr(111)+chr(99)+chr(105)+chr(111)+chr(110)]}')
    time.sleep(0.033)

print('fuzzy final:', api['fuzzy'])
print('calibrado:', m.calibrado, 'pct:', m.calib_progreso)
