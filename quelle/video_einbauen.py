"""Video einbauen: python3 video_einbauen.py ID DATEINAME QUELLE.mp4 TITELBILD.jpg
Komprimiert das Video nach docs/videos/, trägt file+dur beim VIDEOS-Eintrag mit dieser ID ein und baut docs/ neu."""
import sys, re, subprocess, pathlib
vid, name, src, poster = sys.argv[1:5]
root = pathlib.Path(__file__).parent; out = root.parent/'docs'/'videos'; out.mkdir(parents=True, exist_ok=True)
subprocess.run(['ffmpeg','-v','error','-y','-i',src,'-vf','scale=720:1280','-c:v','libx264','-preset','veryfast','-crf','28','-profile:v','main','-pix_fmt','yuv420p','-c:a','aac','-b:a','96k','-movflags','+faststart',str(out/f'{name}.mp4')],check=True)
subprocess.run(['ffmpeg','-v','error','-y','-i',poster,'-vf','scale=540:-2','-q:v','5',str(out/f'{name}.jpg')],check=True)
dur = round(float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',src],capture_output=True,text=True).stdout))
p = root/'index.html'; s = p.read_text()
m = re.search(r'\{id:"%s",[^}]*\}' % re.escape(vid), s); assert m, 'ID nicht gefunden'
e = re.sub(r',file:"[^"]*",dur:"[^"]*"', '', m.group(0))
e = e[:-1] + f',file:"{name}",dur:"{dur} s"}}'
s = s[:m.start()] + e + s[m.end():]; p.write_text(s)
subprocess.run(['python3','-I',str(root/'build_site.py')],check=True)
print(e)
