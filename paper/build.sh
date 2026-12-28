#!/bin/bash
set -euo pipefail
cd paper
mkdir -p build/lib build/classes
cd build/lib
repo=https://repo.papermc.io/repository/maven-public
central=https://repo.maven.apache.org/maven2
get(){ curl -fsSL --retry 3 "$1" -o "$2.jar"; echo "$3  $2.jar"|sha256sum -c -; }
get "$repo/io/papermc/paper/paper-api/1.21.11-R0.1-SNAPSHOT/paper-api-1.21.11-R0.1-20261212.192922-92.jar" paper c577b181c11a8674310e56c92a91e31c010b7f04c9bd10b91c3be18374401070
get "$repo/net/md-5/bungeecord-chat/1.21-R0.2-deprecated+build.21/bungeecord-chat-1.21-R0.2-deprecated+build.21.jar" chat ce930b3ee048520a0ab538eb8d1627b301367fc1b300837235387aded6d89ba1
get "$central/net/kyori/adventure-api/4.26.1/adventure-api-4.26.1.jar" adv 551e536b9ea868f30e72c7900a309b35124ee7d4889fa3b3aed0910299751a26
get "$central/net/kyori/adventure-key/4.26.1/adventure-key-4.26.1.jar" key eec172d63db77b40eb7abeeb25f65eedea89bd30264d057b68b12fecb731be5e
get "$central/net/kyori/examination-api/1.3.0/examination-api-1.3.0.jar" exam c9237ffecb05428f6eff86216246ac70ce0b47b04c08ea7ca35020fde57f8492
get "$central/com/google/code/gson/gson/2.11.0/gson-2.11.0.jar" gson 57928d6e5a6edeb2abd3770a8f95ba44dce45f3b23b7a9dc2b309c581552a78b
get "$central/net/luckperms/api/5.4/api-5.4.jar" lp 086e3971ea63c0b5ad567881b2dfd955acbbffa24fe85ceac8abf54b114ce986
get https://repo.rosewooddev.io/repository/public/org/black_ixx/playerpoints/3.2.7/playerpoints-3.2.7.jar pp f912cf0e05cd680be740379feaf4ec11d1e7d47f9de23a2df5cbd9a4be9ca58a
cd ../..
javac -proc:none --release 21 -encoding UTF-8 -cp 'build/lib/*' -d build/classes *.java
for role in Lobby Main; do
 cp "$role.yml" build/plugin.yml
 jar cf "Twix$role.jar" -C build/classes . -C build plugin.yml -C . config.yml
done
