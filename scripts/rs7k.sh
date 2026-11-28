#!/bin/zsh
# Avvio dell'emulatore RS7000 (MAME, driver rs7000) e gestione della SmartMedia, da qualsiasi cartella.
#
#   rs7k.sh                          avvia l'emulatore (vista Panel)
#   rs7k.sh FILE...                  mette i file sulla SmartMedia e avvia
#   rs7k.sh carica FILE...           mette i file sulla SmartMedia senza avviare
#   rs7k.sh nuova [FILE...]          scheda nuova, vuota o con i soli FILE (la vecchia va in smartmedia.bak)
#   rs7k.sh ls                       elenco dei file sulla scheda
#   rs7k.sh estrai CARTELLA          copia i file della scheda in CARTELLA (es. i salvataggi fatti nell'emulatore)
#   rs7k.sh midi [FILE...]           come l'avvio, con MIDI OUT A su "IAC Driver Bus 1" e MIDI IN da "IAC Driver Bus 2"
#   rs7k.sh usata [FILE...]          come l'avvio, con la vista "Usata" (macchina vissuta: vetro rotto, adesivi)
#   rs7k.sh console [FILE...]        come l'avvio, con questo terminale come console seriale (SCI0, CN23): "?" = aiuto
#   rs7k.sh disco FILE...            mette i file sul disco SCSI (ID 5; creato da 100 MB se manca) senza avviare
#   rs7k.sh disco-ls                 elenco dei file sul disco SCSI
#   rs7k.sh disco-estrai CARTELLA    copia i file del disco SCSI in CARTELLA
#   rs7k.sh cd ISO|CARTELLA          avvia con un CD nel lettore SCSI (ID 4); una cartella diventa un ISO (hdiutil)
#   rs7k.sh aiuto                    questo testo
#
# I file vanno nella root della scheda con nomi 8.3 (es. 01BIGBT4.R2A). Per uno stile .R2A/.R2P viene copiato anche
# il .R3A/.R3P con lo stesso nome, se si trova nella stessa cartella. Un file con lo stesso nome gia' sulla scheda
# viene sostituito. La scheda si modifica solo a MAME chiuso (MAME la riscrive all'uscita); prima di ogni modifica
# la scheda precedente viene copiata in smartmedia.bak.
# Opzioni MAME in piu': variabile RS7K_OPTS, es. RS7K_OPTS="-log" rs7k.sh
# Disco SCSI: MAME/scsi/disco.hd (RS7K_HD per un'altra immagine), usato a ogni avvio se esiste; la RS7000 lo monta
# dalla pagina SCSI Setup (LOAD x3: MOUNT ID 5, F1). CD: RS7K_CD=immagine.iso (o il comando cd).
#
# Per usarlo da ovunque, in ~/.zshrc:  alias rs7k="$HOME/claude/RS7000/scripts/rs7k.sh"

set -e
SELF=${0:A}
ROOT=${SELF:h:h}                       # cartella del progetto (lo script sta in scripts/)
MAME=$ROOT/MAME
CARD=${RS7K_CARD:-$MAME/nvram/rs7000/smartmedia}   # RS7K_CARD: altra immagine (prove)
SM=$ROOT/scripts/smartmedia.py
DISK=${RS7K_HD:-$MAME/scsi/disco.hd}
SD=$ROOT/scripts/scsidisk.py

uso() { sed -n '2,27p' $SELF | sed 's/^# \{0,1\}//'; }

mame_aperto() { pgrep -qx rs7k }

# immagini SCSI (array SCSI): disco (ID 5) se esiste, CD (ID 4) se richiesto
scsi_opts() {
	SCSI=()
	[[ -f $DISK ]] && SCSI+=(-hard $DISK)
	[[ -n $RS7K_CD ]] && SCSI+=(-cdrom ${RS7K_CD:A})
	return 0
}

avvia() {
	scsi_opts
	cd $MAME
	exec ./rs7k rs7000 -rompath roms -view ${RS7K_VIEW:-Panel} $SCSI ${=RS7K_OPTS} "$@"
}

# aggiunge i file alla root del disco SCSI (ricreato con gli stessi file, la stessa dimensione)
scrivi_disco() {
	mame_aperto && { echo "MAME e' aperto: chiudilo prima di cambiare il disco" >&2; exit 1 }
	local x
	for x in "$@"; do [[ -f $x ]] || { echo "file non trovato: $x" >&2; exit 1 }; done
	setopt local_options extended_glob
	local tmp=$(mktemp -d)
	trap "rm -rf $tmp" EXIT
	mkdir -p $tmp/disco
	local mb=${RS7K_HD_MB:-100}
	if [[ -f $DISK ]]; then
		if python3 $SD ls $DISK | grep -q '<DIR>'; then
			echo "il disco ha cartelle (fatte dalla RS7000): questo comando riscrive solo la root, usa un'altra immagine (RS7K_HD)" >&2
			exit 1
		fi
		python3 $SD estrai $DISK $tmp/disco >/dev/null
		mb=$(( $(stat -f %z $DISK) / 1048576 ))
	fi
	local f n
	for f in "${(@f)$(elenco "$@")}"; do
		[[ -z $f ]] && continue
		n=${f:t:u}
		rm -f $tmp/disco/(#i)$n(N)
		cp $f $tmp/disco/$n
		echo "  + $n"
	done
	python3 $SD crea $tmp/nuovo -m $mb $tmp/disco/*(N) >/dev/null
	mkdir -p ${DISK:h}
	[[ -f $DISK ]] && cp $DISK $DISK.bak
	mv $tmp/nuovo $DISK
	echo "Disco SCSI aggiornato ($DISK):"
	python3 $SD ls $DISK
}

# lista dei file da caricare (percorsi assoluti), con il campione abbinato allo stile
elenco() {
	local f g
	for f in "$@"; do
		[[ -f $f ]] || { echo "file non trovato: $f" >&2; exit 1 }
		print -r -- ${f:A}
		case ${f:e:u} in
			R2A) g=${f:r}.R3A ;;
			R2P) g=${f:r}.R3P ;;
			*) g= ;;
		esac
		if [[ -n $g ]]; then
			local c=( ${f:h}/(#i)${g:t}(N) )
			(( ${#c} )) && print -r -- ${c[1]:A}
		fi
	done
}

scrivi_scheda() {   # scrivi_scheda vecchi|nuova FILE...
	local modo=$1; shift
	mame_aperto && { echo "MAME e' aperto: chiudilo prima di cambiare la scheda" >&2; exit 1 }
	local x
	for x in "$@"; do [[ -f $x ]] || { echo "file non trovato: $x" >&2; exit 1 }; done
	setopt local_options extended_glob
	local tmp=$(mktemp -d)
	trap "rm -rf $tmp" EXIT
	mkdir -p $tmp/scheda
	if [[ $modo == vecchi && -f $CARD ]]; then
		python3 $SM estrai $CARD $tmp/scheda >/dev/null
	fi
	local f n
	for f in "${(@f)$(elenco "$@")}"; do
		[[ -z $f ]] && continue
		n=${f:t:u}
		rm -f $tmp/scheda/(#i)$n(N)
		cp $f $tmp/scheda/$n
		echo "  + $n"
	done
	python3 $SM crea $tmp/nuova $tmp/scheda/*(N) >/dev/null
	mkdir -p ${CARD:h}
	[[ -f $CARD ]] && cp $CARD $CARD.bak
	mv $tmp/nuova $CARD
	echo "SmartMedia aggiornata ($CARD):"
	python3 $SM ls $CARD
}

setopt extended_glob
case $1 in
	aiuto|-h|--help) uso ;;
	ls) python3 $SM ls $CARD ;;
	estrai) [[ -n $2 ]] || { uso; exit 1 }; python3 $SM estrai $CARD ${2:A} ;;
	carica) shift; (( $# )) || { uso; exit 1 }; scrivi_scheda vecchi "$@" ;;
	nuova) shift; scrivi_scheda nuova "$@" ;;
	midi)
		shift
		(( $# )) && scrivi_scheda vecchi "$@"
		avvia -midiout1 "IAC Driver Bus 1" -midiin "IAC Driver Bus 2"
		;;
	console)
		# MAME col bitbanger si collega (client) a un server TCP: lo fa nc, che resta in primo piano. Porta 4321
		# (RS7K_CONSOLE_PORT): la 7000 su macOS e' del ricevitore AirPlay. Invio = LF, il driver lo passa come CR.
		shift
		(( $# )) && scrivi_scheda vecchi "$@"
		PORT=${RS7K_CONSOLE_PORT:-4321}
		echo "console seriale su 127.0.0.1:$PORT (chiudere MAME per uscire; la console non fa l'eco dei tasti)"
		scsi_opts
		( sleep 1; cd $MAME; ./rs7k rs7000 -rompath roms -view ${RS7K_VIEW:-Panel} -bitb socket.127.0.0.1:$PORT $SCSI ${=RS7K_OPTS} >/dev/null 2>&1 ) &
		nc -l 127.0.0.1 $PORT
		wait
		;;
	disco) shift; (( $# )) || { uso; exit 1 }; scrivi_disco "$@" ;;
	disco-ls) [[ -f $DISK ]] || { echo "nessun disco: $DISK" >&2; exit 1 }; python3 $SD ls $DISK ;;
	disco-estrai) [[ -n $2 && -f $DISK ]] || { uso; exit 1 }; python3 $SD estrai $DISK ${2:A} ;;
	cd)
		[[ -n $2 ]] || { uso; exit 1 }
		if [[ -d $2 ]]; then
			mkdir -p $MAME/scsi
			rm -f $MAME/scsi/cd.iso
			hdiutil makehybrid -iso -joliet -default-volume-name RS7000CD -o $MAME/scsi/cd.iso $2 >/dev/null
			RS7K_CD=$MAME/scsi/cd.iso
		else
			RS7K_CD=$2
		fi
		export RS7K_CD
		avvia
		;;
	usata)
		shift
		(( $# )) && scrivi_scheda vecchi "$@"
		RS7K_VIEW=Usata avvia
		;;
	"") avvia ;;
	*) scrivi_scheda vecchi "$@"; avvia ;;
esac
