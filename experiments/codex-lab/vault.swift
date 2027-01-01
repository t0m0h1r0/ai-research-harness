import Foundation
import Security
import CryptoKit

func run() throws {
    let args = CommandLine.arguments
    guard args.count == 3, ["seal","open"].contains(args[1]) else { exit(64) }
    let url = URL(fileURLWithPath:args[2])
    let service = "CREST.CodexLab.Backup.v1"
    let query: [String:Any] = [kSecClass as String:kSecClassGenericPassword,
        kSecAttrService as String:service,kSecAttrAccount as String:"local-v1"]
    var search = query
    search[kSecReturnData as String] = true
    var item:CFTypeRef?
    let code = SecItemCopyMatching(search as CFDictionary,&item)
    var key:SymmetricKey
    if code == errSecItemNotFound && args[1]=="seal" && !FileManager.default.fileExists(atPath:url.path) {
        key = SymmetricKey(size:.bits256)
        var entry = query
        entry[kSecValueData as String] = key.withUnsafeBytes { Data($0) }
        entry[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        let add = SecItemAdd(entry as CFDictionary,nil)
        guard add == errSecSuccess else { print("Keychain write",add);exit(1) }
    } else {
        guard code == errSecSuccess, let data = item as? Data, data.count==32 else {
            FileHandle.standardError.write(Data("Keychain read failed \(code)\n".utf8));exit(1)
        }
        key = SymmetricKey(data:data)
    }
    let aad = Data(service.utf8)
    func read() throws -> Data {
        try AES.GCM.open(AES.GCM.SealedBox(combined:Data(contentsOf:url)),using:key,authenticating:aad)
    }
    if args[1]=="seal" {
        let plain = FileHandle.standardInput.readDataToEndOfFile()
        guard plain.count>64 else {exit(2)}
        if FileManager.default.fileExists(atPath:url.path) {
            guard try read()==plain else { print("different snapshot; use a new name");exit(3) }
            print("unchanged")
        } else {
            let box = try AES.GCM.seal(plain,using:key,authenticating:aad)
            try box.combined!.write(to:url,options:.withoutOverwriting)
            guard try read()==plain else {exit(4)}
            print("sealed and verified")
        }
    } else {
        guard isatty(STDOUT_FILENO)==0 else {exit(5)}
        FileHandle.standardOutput.write(try read())
    }
}
do {try run()} catch {FileHandle.standardError.write(Data("vault operation failed\n".utf8));exit(1)}
